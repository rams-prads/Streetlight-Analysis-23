"""
Bank reconciliation (FIN-F22): statements loaded from the bank's file, lines matched to the entries in the bank account by
themselves where there is no doubt and by a person otherwise, items only the bank knows entered through a voucher, and a
reconciliation statement prepared by one person and approved by another.

A direct feed from the bank (E-04) is not built: statements arrive as a CSV file.
"""
import datetime
import uuid
from decimal import Decimal
from typing import Dict, List, Optional, Sequence

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import CASH_KINDS, auto_match, bank_date, reconciliation
from app.core.module_kit import bad_request, conflict, dumps, forbidden, loads, not_found, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinAccountHead, FinBankAccount, FinBankMatch, FinFund, FinPeriod, FinReconciliation, FinStatement, FinStatementLine, FinVoucher,
    FinVoucherLine,
)
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import BankEntryIn, MatchIn, OptionalRemark, ReasonBody, ReconciliationIn, StatementIn
from .banking import bank_dict
from .common import FinContext, audit, csv_response, fin_context, get_setting, next_number, read_csv
from .masters import module_balance_heads
from .vouchers import POSTED_HOOKS, new_voucher, submit_voucher

router = APIRouter()
ZERO = Decimal("0.00")
DAY = datetime.timedelta(days=1)
OPEN_VOUCHER = ("DRAFT", "SUBMITTED", "REJECTED")


def _date(value: datetime.date) -> str:
    return value.strftime("%d %b %Y")


# ------------------------------------------------------------------------------------------------
# Reading the two sides
# ------------------------------------------------------------------------------------------------

async def _account(db: AsyncSession, ctx: FinContext, bank_id: str, lock: bool = False):
    stmt = (select(FinBankAccount, FinAccountHead, FinFund).join(FinAccountHead, FinAccountHead.id == FinBankAccount.account_head_id)
            .join(FinFund, FinFund.id == FinBankAccount.fund_id)
            .where(FinBankAccount.tenant_id == ctx.tenant_id, FinBankAccount.id == bank_id))
    if lock:
        stmt = stmt.with_for_update(of=FinBankAccount)
    row = (await db.execute(stmt)).first()
    if row is None:
        raise not_found("This bank account was not found.")
    return row


def _entry_query(ctx: FinContext, head_id: str):
    """The posted entries of a bank account that a statement line can be paired with. The opening balance is not one: the first
    statement opens with it."""
    return (select(FinVoucherLine, FinVoucher).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
            .where(FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucherLine.account_head_id == head_id, FinVoucher.status == "POSTED",
                   FinVoucher.voucher_type != "OPENING"))


def _matched_entry():
    return exists().where(FinBankMatch.voucher_line_id == FinVoucherLine.id)


def _matched_line():
    return exists().where(FinBankMatch.statement_line_id == FinStatementLine.id)


def _entry(line: FinVoucherLine, voucher: FinVoucher) -> Dict:
    return {"id": line.id, "date": voucher.voucher_date, "amount": money(line.debit - line.credit), "voucherId": voucher.id,
            "voucherNo": voucher.voucher_no, "narration": line.narration or voucher.narration, "reference": voucher.reference}


def _statement_line(x: FinStatementLine) -> Dict:
    return {"id": x.id, "date": x.line_date, "amount": money(x.amount), "description": x.description, "reference": x.reference}


def _out(item: Dict) -> Dict:
    return {**item, "amount": float(item["amount"])}


async def _entries(db: AsyncSession, ctx: FinContext, head_id: str, *conditions) -> List[Dict]:
    rows = (await db.execute(_entry_query(ctx, head_id).where(*conditions)
                             .order_by(FinVoucher.voucher_date, FinVoucher.voucher_no, FinVoucherLine.line_no))).all()
    return [_entry(line, voucher) for line, voucher in rows]


async def _lines(db: AsyncSession, ctx: FinContext, bank_id: str, *conditions) -> List[Dict]:
    rows = (await db.execute(select(FinStatementLine).where(FinStatementLine.tenant_id == ctx.tenant_id,
                                                            FinStatementLine.bank_account_id == bank_id, *conditions)
                             .order_by(FinStatementLine.line_date, FinStatementLine.line_no))).scalars().all()
    return [_statement_line(x) for x in rows]


async def _statements(db: AsyncSession, ctx: FinContext, bank_id: str) -> List[FinStatement]:
    return list((await db.execute(select(FinStatement).where(FinStatement.tenant_id == ctx.tenant_id, FinStatement.bank_account_id == bank_id)
                                  .order_by(FinStatement.date_from))).scalars().all())


async def approved_up_to(db: AsyncSession, tenant_id: str, bank_id: str) -> Optional[datetime.date]:
    return await db.scalar(select(func.max(FinReconciliation.as_of)).where(
        FinReconciliation.tenant_id == tenant_id, FinReconciliation.bank_account_id == bank_id, FinReconciliation.status == "APPROVED"))


async def _group_ends(db: AsyncSession, ctx: FinContext, bank_id: str):
    """For every match: the group each line and entry belongs to, and the latest date in each group."""
    rows = (await db.execute(
        select(FinBankMatch, FinStatementLine.line_date, FinVoucher.voucher_date)
        .outerjoin(FinStatementLine, FinStatementLine.id == FinBankMatch.statement_line_id)
        .outerjoin(FinVoucherLine, FinVoucherLine.id == FinBankMatch.voucher_line_id)
        .outerjoin(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
        .where(FinBankMatch.tenant_id == ctx.tenant_id, FinBankMatch.bank_account_id == bank_id))).all()
    lines, entries, ends = {}, {}, {}
    for match, line_date, voucher_date in rows:
        day = line_date or voucher_date
        ends[match.group_id] = max(ends.get(match.group_id, day), day)
        if match.statement_line_id:
            lines[match.statement_line_id] = match.group_id
        else:
            entries[match.voucher_line_id] = match.group_id
    return lines, entries, ends


async def state(db: AsyncSession, ctx: FinContext, bank: FinBankAccount, as_of: datetime.date) -> Dict:
    """The reconciliation of one account as at a date. A line is outstanding on that date unless it is matched entirely by then."""
    statements = await _statements(db, ctx, bank.id)
    if not statements:
        raise bad_request("Load a bank statement first.")
    first, last = statements[0], statements[-1]
    if as_of < first.date_from - DAY or as_of > last.date_to:
        raise bad_request(f"The statements loaded run from {_date(first.date_from)} to {_date(last.date_to)}. Choose a date in them.")
    group_of_line, group_of_entry, ends = await _group_ends(db, ctx, bank.id)

    def outstanding(items, groups):
        return [i for i in items if i["id"] not in groups or ends[groups[i["id"]]] > as_of]

    lines = await _lines(db, ctx, bank.id, FinStatementLine.line_date <= as_of)
    entries = await _entries(db, ctx, bank.account_head_id, FinVoucher.voucher_date <= as_of)
    book = await db.scalar(select(func.coalesce(func.sum(FinVoucherLine.debit - FinVoucherLine.credit), 0))
                           .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                           .where(FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucherLine.account_head_id == bank.account_head_id,
                                  FinVoucher.status == "POSTED", FinVoucher.voucher_date <= as_of))
    statement_balance = money(first.opening_balance + sum((x["amount"] for x in lines), ZERO))
    book = money(book or 0)
    open_lines, open_entries = outstanding(lines, group_of_line), outstanding(entries, group_of_entry)
    figures = reconciliation(statement_balance, book, [x["amount"] for x in open_lines], [x["amount"] for x in open_entries])
    return {"asOf": as_of, "statementBalance": statement_balance, "bookBalance": book, **figures, "lines": open_lines, "entries": open_entries}


def _figures(found: Dict) -> Dict:
    return {key: float(value) if isinstance(value, Decimal) else value for key, value in found.items() if key not in ("lines", "entries")}


# ------------------------------------------------------------------------------------------------
# Accounts and statements
# ------------------------------------------------------------------------------------------------

@router.get("/recon/accounts")
async def accounts(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                   ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """Where each bank account stands: how far its statements reach, what is unmatched and when it was last reconciled."""
    ctx.require("reconcile.view")
    stmt = (select(FinBankAccount, FinAccountHead, FinFund).join(FinAccountHead, FinAccountHead.id == FinBankAccount.account_head_id)
            .join(FinFund, FinFund.id == FinBankAccount.fund_id).where(FinBankAccount.tenant_id == ctx.tenant_id,
                                                                       FinBankAccount.is_active.is_(True)))
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinBankAccount.bank_name.ilike(like), FinBankAccount.account_number.ilike(like), FinAccountHead.name.ilike(like),
                              FinFund.name.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinAccountHead.code), skip, limit)
    items = [await account_summary(db, ctx, bank, head, fund) for bank, head, fund in rows]
    return page(items, total, skip, limit)


async def account_summary(db: AsyncSession, ctx: FinContext, bank: FinBankAccount, head: FinAccountHead, fund: FinFund) -> Dict:
    statements = await _statements(db, ctx, bank.id)
    last = statements[-1] if statements else None
    lines = entries = 0
    if last:
        lines = await db.scalar(select(func.count(FinStatementLine.id)).where(
            FinStatementLine.tenant_id == ctx.tenant_id, FinStatementLine.bank_account_id == bank.id, ~_matched_line())) or 0
        entries = len(await _entries(db, ctx, head.id, FinVoucher.voucher_date <= last.date_to, ~_matched_entry()))
    waiting = await db.scalar(select(FinReconciliation.id).where(FinReconciliation.tenant_id == ctx.tenant_id,
                                                                 FinReconciliation.bank_account_id == bank.id,
                                                                 FinReconciliation.status == "PREPARED"))
    book = await db.scalar(select(func.coalesce(func.sum(FinVoucherLine.debit - FinVoucherLine.credit), 0))
                           .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                           .where(FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucherLine.account_head_id == head.id,
                                  FinVoucher.status == "POSTED"))
    return {**bank_dict(bank, head, fund), "statementsFrom": statements[0].date_from if statements else None,
            "statementsTo": last.date_to if last else None, "statementBalance": float(last.closing_balance) if last else None,
            "bookBalance": float(money(book or 0)), "unmatchedLines": lines, "unmatchedEntries": entries,
            "reconciledTo": await approved_up_to(db, ctx.tenant_id, bank.id), "waitingId": waiting}


@router.get("/recon/accounts/{bank_id}")
async def account(bank_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("reconcile.view")
    return await account_summary(db, ctx, *(await _account(db, ctx, bank_id)))


def _statement_dict(s: FinStatement, latest: bool = False) -> Dict:
    return {"id": s.id, "from": s.date_from, "to": s.date_to, "openingBalance": float(s.opening_balance),
            "closingBalance": float(s.closing_balance), "lines": s.line_count, "fileName": s.source_name, "importedBy": s.imported_by,
            "importedAt": s.imported_at, "isLatest": latest}


@router.get("/recon/statements")
async def list_statements(bank_account_id: str = Query(..., alias="bankAccountId"), search: Optional[str] = Query(None),
                          skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                          ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("reconcile.view")
    stmt = select(FinStatement).where(FinStatement.tenant_id == ctx.tenant_id, FinStatement.bank_account_id == bank_account_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinStatement.source_name.ilike(like), FinStatement.imported_by.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinStatement.date_from.desc()), skip, limit)
    latest = await db.scalar(select(func.max(FinStatement.date_to)).where(FinStatement.tenant_id == ctx.tenant_id,
                                                                          FinStatement.bank_account_id == bank_account_id))
    return page([_statement_dict(s, s.date_to == latest) for (s,) in rows], total, skip, limit)


def _amount(text: str) -> Decimal:
    return money(text.replace(",", "").strip() or 0)


def _read_lines(payload: StatementIn) -> List[Dict]:
    """The rows of a statement file, every one checked, and the balances proved. Raises with everything that is wrong."""
    out: List[Dict] = []
    if payload.csv.strip():
        try:
            rows = read_csv(payload.csv, ["date", "description", "withdrawal", "deposit"])
        except ValueError as exc:
            raise bad_request(str(exc))
        errors: List[str] = []
        for number, r in enumerate(rows, start=2):
            try:
                day = bank_date(r["date"])
                withdrawal, deposit = _amount(r["withdrawal"]), _amount(r["deposit"])
            except (ValueError, ArithmeticError):
                errors.append(f"Row {number}: needs a date like 30-11-2026 and amounts in numbers.")
                continue
            if day < payload.date_from or day > payload.date_to:
                errors.append(f"Row {number}: {_date(day)} is outside the statement's dates.")
            elif withdrawal < 0 or deposit < 0 or (withdrawal == 0) == (deposit == 0):
                errors.append(f"Row {number}: give either a withdrawal or a deposit.")
            elif not r["description"]:
                errors.append(f"Row {number}: needs a description.")
            else:
                out.append({"date": day, "description": r["description"][:300], "reference": (r.get("reference") or "")[:80] or None,
                            "amount": money(deposit - withdrawal)})
        if errors:
            more = f" (and {len(errors) - 10} more)" if len(errors) > 10 else ""
            raise bad_request("Nothing was loaded. " + " ".join(errors[:10]) + more)
    expected = money(payload.opening_balance + sum((x["amount"] for x in out), ZERO))
    if expected != money(payload.closing_balance):
        raise bad_request(f"Nothing was loaded. The opening balance and the lines come to ₹{expected:,.2f}, not the closing balance of "
                          f"₹{payload.closing_balance:,.2f}. Check that no line is missing.")
    return out


async def import_statement(db: AsyncSession, ctx: FinContext, payload: StatementIn) -> Dict:
    """Saves a statement and pairs what is certain. The caller commits."""
    bank, _, _ = await _account(db, ctx, payload.bank_account_id, lock=True)
    if not bank.is_active:
        raise bad_request("Choose a bank account that is in use.")
    if payload.date_from > payload.date_to:
        raise bad_request("The statement's first date is after its last.")
    if payload.date_to > today():
        raise bad_request("A statement cannot run past today.")
    statements = await _statements(db, ctx, bank.id)
    if statements:
        last = statements[-1]
        if payload.date_from != last.date_to + DAY:
            raise bad_request(f"The next statement must start on {_date(last.date_to + DAY)}, where the last one stopped.")
        if money(payload.opening_balance) != money(last.closing_balance):
            raise bad_request(f"This statement should open with ₹{last.closing_balance:,.2f}, what the last one closed with.")
    rows = _read_lines(payload)
    statement = FinStatement(tenant_id=ctx.tenant_id, bank_account_id=bank.id, date_from=payload.date_from, date_to=payload.date_to,
                             opening_balance=money(payload.opening_balance), closing_balance=money(payload.closing_balance),
                             line_count=len(rows), source_name=payload.file_name, imported_by=ctx.username)
    db.add(statement)
    await db.flush()
    for number, r in enumerate(rows, start=1):
        db.add(FinStatementLine(tenant_id=ctx.tenant_id, statement_id=statement.id, bank_account_id=bank.id, line_no=number,
                                line_date=r["date"], description=r["description"], reference=r["reference"], amount=r["amount"]))
    await db.flush()
    matched = await match_certain(db, ctx, bank)
    audit(db, ctx, "STATEMENT_LOADED", "statement", statement.id, None, {"lines": len(rows), "matched": matched})
    await db.flush()
    return {**_statement_dict(statement, True), "matchedLines": matched}


@router.post("/recon/statements", status_code=201)
async def load_statement(payload: StatementIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("reconcile.prepare")
    result = await import_statement(db, ctx, payload)
    await db.commit()
    return result


@router.delete("/recon/statements/{statement_id}")
async def remove_statement(statement_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Takes a wrongly loaded statement out again. Only the latest one, and only while no approved reconciliation rests on it."""
    ctx.require("reconcile.prepare")
    statement = await db.scalar(select(FinStatement).where(FinStatement.tenant_id == ctx.tenant_id, FinStatement.id == statement_id))
    if statement is None:
        raise not_found("This statement was not found.")
    await _account(db, ctx, statement.bank_account_id, lock=True)
    if (await _statements(db, ctx, statement.bank_account_id))[-1].id != statement.id:
        raise conflict("Only the latest statement can be removed. Remove the later ones first.")
    held = await db.scalar(select(FinReconciliation.id).where(
        FinReconciliation.tenant_id == ctx.tenant_id, FinReconciliation.bank_account_id == statement.bank_account_id,
        FinReconciliation.status.in_(("PREPARED", "APPROVED")), FinReconciliation.as_of >= statement.date_from).limit(1))
    if held:
        raise conflict("A reconciliation rests on this statement, so it stays.")
    ids = select(FinStatementLine.id).where(FinStatementLine.statement_id == statement.id)
    groups = select(FinBankMatch.group_id).where(FinBankMatch.statement_line_id.in_(ids))
    group_ids = list((await db.execute(groups)).scalars().all())
    if group_ids:
        await db.execute(delete(FinBankMatch).where(FinBankMatch.tenant_id == ctx.tenant_id, FinBankMatch.group_id.in_(group_ids)))
    await db.execute(delete(FinStatementLine).where(FinStatementLine.statement_id == statement.id))
    audit(db, ctx, "STATEMENT_REMOVED", "statement", statement.id, {"from": statement.date_from, "to": statement.date_to}, None)
    await db.delete(statement)
    await db.commit()
    return {"removed": True}


# ------------------------------------------------------------------------------------------------
# Matching
# ------------------------------------------------------------------------------------------------

def _add_match(db: AsyncSession, ctx: FinContext, bank_id: str, line_ids: Sequence[str], entry_ids: Sequence[str], rule: str) -> str:
    group = str(uuid.uuid4())
    for line_id in line_ids:
        db.add(FinBankMatch(tenant_id=ctx.tenant_id, bank_account_id=bank_id, group_id=group, statement_line_id=line_id, rule=rule,
                            matched_by=ctx.username))
    for entry_id in entry_ids:
        db.add(FinBankMatch(tenant_id=ctx.tenant_id, bank_account_id=bank_id, group_id=group, voucher_line_id=entry_id, rule=rule,
                            matched_by=ctx.username))
    return group


async def match_certain(db: AsyncSession, ctx: FinContext, bank: FinBankAccount) -> int:
    """Pairs whatever can be paired without judgement. Returns how many statement lines that settled."""
    lines = await _lines(db, ctx, bank.id, ~_matched_line())
    entries = await _entries(db, ctx, bank.account_head_id, ~_matched_entry())
    days = int(await get_setting(db, ctx.tenant_id, "banking.matchDays"))
    settled = 0
    for line_ids, entry_ids, rule in auto_match(lines, entries, days):
        _add_match(db, ctx, bank.id, line_ids, entry_ids, rule)
        settled += len(line_ids)
    await db.flush()
    return settled


@router.post("/recon/accounts/{bank_id}/auto-match")
async def run_matching(bank_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("reconcile.prepare")
    bank, _, _ = await _account(db, ctx, bank_id, lock=True)
    matched = await match_certain(db, ctx, bank)
    audit(db, ctx, "STATEMENT_MATCHED", "bank", bank.id, None, {"matched": matched})
    await db.commit()
    return {"matchedLines": matched}


async def _waiting_vouchers(db: AsyncSession, ctx: FinContext, line_ids: Sequence[str]) -> Dict[str, Dict]:
    """statement line id -> the voucher being prepared to put it in the books."""
    if not line_ids:
        return {}
    rows = (await db.execute(select(FinVoucher).where(
        FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.status.in_(OPEN_VOUCHER),
        or_(*[FinVoucher.source_key.like(f"BANKLINE:{i}:%") for i in line_ids])))).scalars().all()
    return {v.source_key.split(":")[1]: {"id": v.id, "number": v.draft_no, "status": v.status} for v in rows}


@router.get("/recon/lines")
async def unmatched_lines(bank_account_id: str = Query(..., alias="bankAccountId"), search: Optional[str] = Query(None),
                          skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                          ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The worklist: lines on the statement that nothing in the books answers to yet."""
    ctx.require("reconcile.view")
    stmt = select(FinStatementLine).where(FinStatementLine.tenant_id == ctx.tenant_id, FinStatementLine.bank_account_id == bank_account_id,
                                          ~_matched_line())
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinStatementLine.description.ilike(like), FinStatementLine.reference.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinStatementLine.line_date, FinStatementLine.line_no), skip, limit)
    waiting = await _waiting_vouchers(db, ctx, [x.id for (x,) in rows])
    return page([{**_out(_statement_line(x)), "voucher": waiting.get(x.id)} for (x,) in rows], total, skip, limit)


@router.get("/recon/entries")
async def unmatched_entries(bank_account_id: str = Query(..., alias="bankAccountId"), search: Optional[str] = Query(None),
                            up_to: Optional[datetime.date] = Query(None, alias="upTo"),
                            skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                            ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """Entries in the bank account that no statement line answers to yet: cheques not presented, deposits not credited."""
    ctx.require("reconcile.view")
    bank, head, _ = await _account(db, ctx, bank_account_id)
    stmt = _entry_query(ctx, head.id).where(~_matched_entry())
    if up_to:
        stmt = stmt.where(FinVoucher.voucher_date <= up_to)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinVoucher.voucher_no.ilike(like), FinVoucher.narration.ilike(like), FinVoucher.reference.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinVoucher.voucher_date, FinVoucher.voucher_no, FinVoucherLine.line_no), skip, limit)
    return page([_out(_entry(line, voucher)) for line, voucher in rows], total, skip, limit)


@router.get("/recon/matches")
async def list_matches(bank_account_id: str = Query(..., alias="bankAccountId"), search: Optional[str] = Query(None),
                       skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                       ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("reconcile.view")
    stmt = (select(FinBankMatch.group_id, func.max(FinBankMatch.matched_at).label("at"))
            .where(FinBankMatch.tenant_id == ctx.tenant_id, FinBankMatch.bank_account_id == bank_account_id))
    if search and search.strip():
        like = f"%{search.strip()}%"
        lines = select(FinStatementLine.id).where(or_(FinStatementLine.description.ilike(like), FinStatementLine.reference.ilike(like)))
        entries = (select(FinVoucherLine.id).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                   .where(or_(FinVoucher.voucher_no.ilike(like), FinVoucher.narration.ilike(like), FinVoucher.reference.ilike(like))))
        found = select(FinBankMatch.group_id).where(or_(FinBankMatch.statement_line_id.in_(lines), FinBankMatch.voucher_line_id.in_(entries)))
        stmt = stmt.where(FinBankMatch.group_id.in_(found))
    stmt = stmt.group_by(FinBankMatch.group_id)
    rows, total = await paginate(db, stmt.order_by(func.max(FinBankMatch.matched_at).desc(), FinBankMatch.group_id), skip, limit)
    ids = [r.group_id for r in rows]
    matches = (await db.execute(select(FinBankMatch).where(FinBankMatch.tenant_id == ctx.tenant_id,
                                                           FinBankMatch.group_id.in_(ids or [""])))).scalars().all()
    lines = {x.id: x for x in (await db.execute(select(FinStatementLine).where(
        FinStatementLine.id.in_([m.statement_line_id for m in matches if m.statement_line_id] or [""])))).scalars().all()}
    entries = {line.id: (line, voucher) for line, voucher in (await db.execute(
        select(FinVoucherLine, FinVoucher).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
        .where(FinVoucherLine.id.in_([m.voucher_line_id for m in matches if m.voucher_line_id] or [""])))).all()}
    locked_to = await approved_up_to(db, ctx.tenant_id, bank_account_id)
    items = []
    for group_id in ids:
        mine = [m for m in matches if m.group_id == group_id]
        s = [_statement_line(lines[m.statement_line_id]) for m in mine if m.statement_line_id]
        b = [_entry(*entries[m.voucher_line_id]) for m in mine if m.voucher_line_id]
        end = max(x["date"] for x in s + b)
        locked = bool(locked_to and end <= locked_to)
        items.append({"groupId": group_id, "rule": mine[0].rule, "matchedBy": mine[0].matched_by, "matchedAt": mine[0].matched_at,
                      "date": end, "amount": float(sum((x["amount"] for x in (s or b)), ZERO)), "lines": [_out(x) for x in s],
                      "entries": [_out(x) for x in b], "locked": locked})
    return page(items, total, skip, limit)


@router.post("/recon/match", status_code=201)
async def match_by_hand(payload: MatchIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("reconcile.prepare")
    bank, head, _ = await _account(db, ctx, payload.bank_account_id, lock=True)
    line_ids, entry_ids = list(dict.fromkeys(payload.statement_line_ids)), list(dict.fromkeys(payload.entry_ids))
    lines = await _lines(db, ctx, bank.id, FinStatementLine.id.in_(line_ids or [""]), ~_matched_line())
    entries = await _entries(db, ctx, head.id, FinVoucherLine.id.in_(entry_ids or [""]), ~_matched_entry())
    if len(lines) != len(line_ids) or len(entries) != len(entry_ids):
        raise conflict("One of these is already matched or no longer in the list. Refresh and choose again.")
    if not lines and not entries:
        raise bad_request("Choose what to match.")
    bank_side = money(sum((x["amount"] for x in lines), ZERO))
    book_side = money(sum((x["amount"] for x in entries), ZERO))
    rule = "MANUAL"
    if not lines:
        statements = await _statements(db, ctx, bank.id)
        if statements and all(e["date"] < statements[0].date_from for e in entries):
            rule = "EARLIER"  # on the bank's side before the first statement loaded here
        elif book_side != 0 or len(entries) < 2:
            raise bad_request("Entries can be matched without a statement line only when they cancel each other out.")
    elif not entries:
        if bank_side != 0 or len(lines) < 2:
            raise bad_request("Statement lines can be matched without an entry only when they cancel each other out.")
    elif bank_side != book_side:
        raise bad_request(f"The statement lines come to ₹{bank_side:,.2f} and the entries to ₹{book_side:,.2f}. They must be equal.")
    group = _add_match(db, ctx, bank.id, line_ids, entry_ids, rule)
    audit(db, ctx, "BANK_MATCHED", "bankMatch", group, None, {"lines": len(line_ids), "entries": len(entry_ids), "amount": float(bank_side or book_side)})
    await db.commit()
    return {"groupId": group, "rule": rule}


@router.post("/recon/matches/{group_id}/undo")
async def unmatch(group_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("reconcile.prepare")
    first = await db.scalar(select(FinBankMatch).where(FinBankMatch.tenant_id == ctx.tenant_id, FinBankMatch.group_id == group_id).limit(1))
    if first is None:
        raise not_found("This match was not found.")
    bank, _, _ = await _account(db, ctx, first.bank_account_id, lock=True)
    _, _, ends = await _group_ends(db, ctx, bank.id)
    locked_to = await approved_up_to(db, ctx.tenant_id, bank.id)
    if locked_to and ends[group_id] <= locked_to:
        raise conflict(f"This match is part of the reconciliation approved up to {_date(locked_to)}, so it stays.")
    await db.execute(delete(FinBankMatch).where(FinBankMatch.tenant_id == ctx.tenant_id, FinBankMatch.group_id == group_id))
    audit(db, ctx, "BANK_UNMATCHED", "bankMatch", group_id)
    await db.commit()
    return {"undone": True}


@router.post("/recon/lines/{line_id}/voucher", status_code=201)
async def enter_in_books(line_id: str, payload: BankEntryIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Something only the bank knew (charges, interest, a direct credit): a voucher for it, which matches the line once approved."""
    ctx.require("voucher.prepare")
    line = await db.scalar(select(FinStatementLine).where(FinStatementLine.tenant_id == ctx.tenant_id, FinStatementLine.id == line_id,
                                                          ~_matched_line()))
    if line is None:
        raise conflict("This line is already matched. Refresh the list.")
    bank, head, fund = await _account(db, ctx, line.bank_account_id, lock=True)
    if line.id in await _waiting_vouchers(db, ctx, [line.id]):
        raise conflict("A voucher for this line is already waiting. Approve or discard it first.")
    other = await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id == payload.head_id))
    if other is None or other.id == head.id:
        raise bad_request("Choose the other account for this entry.")
    if other.id in set((await db.execute(module_balance_heads(ctx.tenant_id))).scalars().all()):
        raise bad_request("That account holds a module's balances. Record the money in the module and it posts across.")
    when, narration = line.line_date, payload.narration
    period = await db.scalar(select(FinPeriod).where(FinPeriod.tenant_id == ctx.tenant_id, FinPeriod.start_date <= when,
                                                     FinPeriod.end_date >= when))
    if period is None or period.status == "CLOSED":
        when, narration = today(), f"{narration} (on the bank statement on {_date(line.line_date)})"
    size = abs(money(line.amount))
    into = line.amount > 0
    kind = "CONTRA" if other.kind in CASH_KINDS else ("RECEIPT" if into else "PAYMENT")

    def entry(head_id, debit, credit):
        return {"account_head_id": head_id, "function_id": payload.function_id, "ward_id": None, "debit": debit, "credit": credit,
                "narration": None}

    lines = [entry(head.id, size if into else ZERO, ZERO if into else size), entry(other.id, ZERO if into else size, size if into else ZERO)]
    voucher = await new_voucher(db, ctx, voucher_type=kind, fund_id=fund.id, voucher_date=when, narration=narration[:1000],
                                reference=line.reference, source_module="BANK",
                                source_key=f"BANKLINE:{line.id}:{await next_number(db, ctx.tenant_id, 'bank-line')}", lines=lines)
    await submit_voucher(db, ctx, voucher)
    await db.commit()
    return {"voucherId": voucher.id, "number": voucher.draft_no}


async def _on_posted(db: AsyncSession, ctx: FinContext, voucher: FinVoucher) -> None:
    """A voucher made from a statement line answers to that line as soon as it is in the books."""
    if not (voucher.source_key or "").startswith("BANKLINE:"):
        return
    line = await db.scalar(select(FinStatementLine).where(FinStatementLine.tenant_id == ctx.tenant_id,
                                                          FinStatementLine.id == voucher.source_key.split(":")[1], ~_matched_line()))
    if line is None:
        return
    bank = await db.scalar(select(FinBankAccount).where(FinBankAccount.id == line.bank_account_id))
    entry = await db.scalar(select(FinVoucherLine.id).where(FinVoucherLine.voucher_id == voucher.id,
                                                            FinVoucherLine.account_head_id == bank.account_head_id))
    if entry:
        _add_match(db, ctx, bank.id, [line.id], [entry], "ENTRY")


POSTED_HOOKS.append(_on_posted)


# ------------------------------------------------------------------------------------------------
# The reconciliation statement
# ------------------------------------------------------------------------------------------------

@router.get("/recon/position")
async def position(bank_account_id: str = Query(..., alias="bankAccountId"), as_of: datetime.date = Query(..., alias="asOf"),
                   ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """From the balance in the books to the balance on the statement, as at a date."""
    ctx.require("reconcile.view")
    bank, _, _ = await _account(db, ctx, bank_account_id)
    found = await state(db, ctx, bank, as_of)
    waiting = await db.scalar(select(FinReconciliation.id).where(FinReconciliation.tenant_id == ctx.tenant_id,
                                                                 FinReconciliation.bank_account_id == bank.id,
                                                                 FinReconciliation.status == "PREPARED"))
    done = await approved_up_to(db, ctx.tenant_id, bank.id)
    blocker = None
    if waiting:
        blocker = "A reconciliation of this account is already waiting for approval."
    elif done and as_of <= done:
        blocker = f"This account is already reconciled up to {_date(done)}."
    elif found["unexplained"] != 0:
        blocker = "The difference has to be explained first."
    return {**_figures(found), "outstandingEntries": len(found["entries"]), "outstandingLines": len(found["lines"]),
            "canPrepare": ctx.can("reconcile.prepare") and blocker is None, "blocker": blocker if ctx.can("reconcile.prepare") else None}


def _snapshot(found: Dict) -> Dict:
    return {**_figures(found), "entries": [_out(x) for x in found["entries"]], "lines": [_out(x) for x in found["lines"]]}


async def prepare_reconciliation(db: AsyncSession, ctx: FinContext, payload: ReconciliationIn) -> FinReconciliation:
    bank, _, _ = await _account(db, ctx, payload.bank_account_id, lock=True)
    found = await state(db, ctx, bank, payload.as_of)
    if found["unexplained"] != 0:
        raise bad_request(f"₹{abs(found['unexplained']):,.2f} is not explained. Check the statement's opening balance and the matches.")
    if await db.scalar(select(FinReconciliation.id).where(FinReconciliation.tenant_id == ctx.tenant_id,
                                                          FinReconciliation.bank_account_id == bank.id,
                                                          FinReconciliation.status == "PREPARED")):
        raise conflict("A reconciliation of this account is already waiting for approval.")
    done = await approved_up_to(db, ctx.tenant_id, bank.id)
    if done and payload.as_of <= done:
        raise conflict(f"This account is already reconciled up to {_date(done)}.")
    row = FinReconciliation(tenant_id=ctx.tenant_id, number=f"REC-{await next_number(db, ctx.tenant_id, 'reconciliation'):05d}",
                            bank_account_id=bank.id, as_of=payload.as_of, statement_balance=found["statementBalance"],
                            book_balance=found["bookBalance"], snapshot_json=dumps(_snapshot(found)), note=payload.note,
                            prepared_by=ctx.username)
    db.add(row)
    await db.flush()
    audit(db, ctx, "RECONCILIATION_PREPARED", "reconciliation", row.id, None, {"number": row.number, "asOf": row.as_of})
    return row


async def _reconciliation(db: AsyncSession, ctx: FinContext, rec_id: str, lock: bool = False) -> FinReconciliation:
    stmt = select(FinReconciliation).where(FinReconciliation.tenant_id == ctx.tenant_id, FinReconciliation.id == rec_id)
    if lock:
        stmt = stmt.with_for_update()
    row = await db.scalar(stmt)
    if row is None:
        raise not_found("This reconciliation was not found.")
    return row


async def _changed(db: AsyncSession, ctx: FinContext, row: FinReconciliation) -> bool:
    bank, _, _ = await _account(db, ctx, row.bank_account_id)
    then = loads(row.snapshot_json, {})
    now = _snapshot(await state(db, ctx, bank, row.as_of))
    key = lambda s: (s["statementBalance"], s["bookBalance"], sorted(x["id"] for x in s["entries"]), sorted(x["id"] for x in s["lines"]))  # noqa: E731
    return key(then) != key(now)


async def _row(db: AsyncSession, ctx: FinContext, row: FinReconciliation) -> Dict:
    bank, head, fund = await _account(db, ctx, row.bank_account_id)
    mine = row.prepared_by == ctx.username
    waiting = row.status == "PREPARED"
    return {"id": row.id, "number": row.number, "bankAccountId": bank.id, "bankLabel": bank_dict(bank, head, fund)["label"], "asOf": row.as_of,
            "statementBalance": float(row.statement_balance), "bookBalance": float(row.book_balance), "note": row.note, "status": row.status,
            "preparedBy": row.prepared_by, "preparedAt": row.prepared_at, "decidedBy": row.decided_by, "decidedAt": row.decided_at,
            "remark": row.remark, "canApprove": waiting and ctx.can("reconcile.approve") and not mine,
            "canReject": waiting and ctx.can("reconcile.approve") and not mine, "canWithdraw": waiting and mine,
            "blocker": "You prepared this, so someone else approves it." if waiting and mine and ctx.can("reconcile.approve") else None}


@router.get("/recon/reconciliations")
async def list_reconciliations(search: Optional[str] = Query(None), bank_account_id: Optional[str] = Query(None, alias="bankAccountId"),
                               status: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                               ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("reconcile.view")
    stmt = select(FinReconciliation).where(FinReconciliation.tenant_id == ctx.tenant_id)
    if bank_account_id:
        stmt = stmt.where(FinReconciliation.bank_account_id == bank_account_id)
    if status:
        stmt = stmt.where(FinReconciliation.status == status)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinReconciliation.number.ilike(like), FinReconciliation.note.ilike(like), FinReconciliation.prepared_by.ilike(like)))
    rows, total = await paginate(db, stmt.order_by(FinReconciliation.as_of.desc(), FinReconciliation.number.desc()), skip, limit)
    return page([await _row(db, ctx, r) for (r,) in rows], total, skip, limit)


@router.post("/recon/reconciliations", status_code=201)
async def create_reconciliation(payload: ReconciliationIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("reconcile.prepare")
    row = await prepare_reconciliation(db, ctx, payload)
    await db.commit()
    return await _row(db, ctx, row)


@router.get("/recon/reconciliations/{rec_id}")
async def get_reconciliation(rec_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("reconcile.view")
    row = await _reconciliation(db, ctx, rec_id)
    return {**await _row(db, ctx, row), "figures": loads(row.snapshot_json, {}),
            "booksChanged": row.status != "REJECTED" and await _changed(db, ctx, row)}


async def approve_reconciliation(db: AsyncSession, ctx: FinContext, row: FinReconciliation, remark: Optional[str] = None) -> None:
    if row.status != "PREPARED":
        raise conflict("This reconciliation is not waiting for approval.")
    if row.prepared_by == ctx.username:
        raise forbidden("You prepared this, so someone else approves it.")
    if await _changed(db, ctx, row):
        raise conflict("The books or the matches have changed since this was prepared. Send it back and prepare it again.")
    row.status, row.decided_by, row.decided_at, row.remark = "APPROVED", ctx.username, utcnow(), remark
    audit(db, ctx, "RECONCILIATION_APPROVED", "reconciliation", row.id, None, {"number": row.number})
    await db.flush()


@router.post("/recon/reconciliations/{rec_id}/approve")
async def approve(rec_id: str, payload: OptionalRemark, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("reconcile.approve")
    row = await _reconciliation(db, ctx, rec_id, lock=True)
    await approve_reconciliation(db, ctx, row, payload.remark)
    await db.commit()
    return await _row(db, ctx, row)


@router.post("/recon/reconciliations/{rec_id}/reject")
async def reject(rec_id: str, payload: ReasonBody, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Sends it back. The person who prepared it may also take it back this way."""
    row = await _reconciliation(db, ctx, rec_id, lock=True)
    if row.status != "PREPARED":
        raise conflict("This reconciliation is not waiting for approval.")
    if row.prepared_by != ctx.username:
        ctx.require("reconcile.approve")
    row.status, row.decided_by, row.decided_at, row.remark = "REJECTED", ctx.username, utcnow(), payload.reason
    audit(db, ctx, "RECONCILIATION_REJECTED", "reconciliation", row.id, None, {"reason": payload.reason})
    await db.commit()
    return await _row(db, ctx, row)


@router.get("/recon/reconciliations/{rec_id}/export")
async def export_reconciliation(rec_id: str, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("reconcile.view")
    row = await _reconciliation(db, ctx, rec_id)
    bank, head, fund = await _account(db, ctx, row.bank_account_id)
    f = loads(row.snapshot_json, {})
    notes = (["SAMPLE CHART - not the city's official chart of accounts"] if await get_setting(db, ctx.tenant_id, "chart.source") == "SAMPLE" else []) + [
        f"Bank reconciliation {row.number} of {bank_dict(bank, head, fund)['label']} as at {row.as_of}",
        f"Status {row.status}; prepared by {row.prepared_by}" + (f"; approved by {row.decided_by}" if row.status == "APPROVED" else "")]
    body = [["Balance in the books", "", "", f"{f['bookBalance']:.2f}"],
            ["Less: deposits not yet credited by the bank", "", "", f"{f['depositsNotCredited']:.2f}"],
            ["Add: payments not yet presented", "", "", f"{f['paymentsNotPresented']:.2f}"],
            ["Add: bank credits not in the books", "", "", f"{f['bankCreditsNotBooked']:.2f}"],
            ["Less: bank debits not in the books", "", "", f"{f['bankDebitsNotBooked']:.2f}"],
            ["Balance on the statement", "", "", f"{f['statementBalance']:.2f}"], ["", "", "", ""]]
    body += [["Book entry not on the statement", e["date"], f"{e['voucherNo']} {e['narration']}", f"{e['amount']:.2f}"] for e in f["entries"]]
    body += [["Statement line not in the books", x["date"], f"{x['reference'] or ''} {x['description']}".strip(), f"{x['amount']:.2f}"] for x in f["lines"]]
    return csv_response(f"reconciliation-{row.number}.csv", ["item", "date", "details", "amount"], body, notes)
