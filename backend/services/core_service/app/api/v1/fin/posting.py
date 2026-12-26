"""
Money in, posted automatically (FIN-F07, FIN-FR-007): module subledger entries and confirmed bank deposits become vouchers, one
per module, day and kind. Nothing posts twice (every source record is linked once), nothing is dropped (what cannot be mapped
goes to suspense and is listed until it is moved out), and the books can always be compared with the modules.
"""
import datetime
import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_calc import CASH_KINDS, GROUP_NAMES, entry_legs, posting_group, voucher_number
from app.core.module_kit import bad_request, conflict, dumps, loads, not_found, page, paginate, today, utcnow
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinAccountHead, FinFunction, FinFund, FinHeadMap, FinPeriod, FinPostingRun, FinRealisation, FinRemittanceBank, FinBankAccount,
    FinSourceLink, FinVoucher, FinVoucherLine, FinYear,
)
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import LinkSwitch, MapIn, PostingSetupIn
from .codes import line_code, offices
from .common import FinContext, audit, fin_context, get_setting, next_number, set_setting
from .sources import MODULES, Module, close_ids_of, module_of

router = APIRouter()
SYSTEM = "system:postings"
ZERO = Decimal("0.00")

BALANCE_CODES = {
    "BUCKET:CURRENT": "Money owed: this period", "BUCKET:ARREAR": "Money owed: earlier periods", "BUCKET:FEE": "Money owed: fees and charges",
    "BUCKET:PENALTY": "Money owed: interest and late fees", "BUCKET:ADVANCE": "Advance paid by citizens", "BUCKET:DEPOSIT": "Security deposits held",
}
SPECIAL_CODES = {
    "MODE:CASH": "Collected in cash", "MODE:CHEQUE": "Collected by cheque or draft", "MODE:ONLINE": "Collected online, waiting for settlement",
    "OPENING": "Arrears brought in from the old system", "REFUNDS_PAYABLE": "Refunds approved, not yet paid",
    "DEPOSIT_CLEARING": "Deposits billed, not yet held", "SUSPENSE": "Suspense: entries that have no account",
}
DEPOSIT_CODES, HOLD_DEPOSITS = ("BUCKET:DEPOSIT", "DEPOSIT_CLEARING"), ("WTR", "UCH", "TPL")  # only these modules hold refundable deposits


async def source_codes(db: AsyncSession, tenant_id: str, module: Module) -> List[Tuple[str, str]]:
    """Everything that needs an account for this module: balances, ways of paying, special cases and the module's own codes."""
    fixed = [(c, label) for c, label in {**BALANCE_CODES, **SPECIAL_CODES}.items() if module.code in HOLD_DEPOSITS or c not in DEPOSIT_CODES]
    heads = await module.account_codes(db, tenant_id)
    own: Dict[str, str] = {}
    for component, code in heads.items():
        own.setdefault(code, component.replace("_", " ").capitalize())
    return fixed + sorted(((code, f"{label} ({code})") for code, label in own.items()), key=lambda x: x[0])


async def head_map(db: AsyncSession, tenant_id: str, module_code: str) -> Dict[str, FinAccountHead]:
    """source code -> account, leaving out accounts that are closed or only headings: those entries go to suspense."""
    rows = (await db.execute(select(FinHeadMap.source_code, FinAccountHead).join(FinAccountHead, FinAccountHead.id == FinHeadMap.account_head_id)
                             .where(FinHeadMap.tenant_id == tenant_id, FinHeadMap.module == module_code,
                                    FinAccountHead.is_active.is_(True), FinAccountHead.is_posting.is_(True)))).all()
    return {code: head for code, head in rows}


async def module_setup(db: AsyncSession, tenant_id: str, module_code: str) -> Dict:
    return (await get_setting(db, tenant_id, "posting.modules")).get(module_code, {})


async def begin_date(db: AsyncSession, tenant_id: str) -> Optional[datetime.date]:
    value = await get_setting(db, tenant_id, "posting.beginDate")
    return datetime.date.fromisoformat(value) if value else None


async def bank_head(db: AsyncSession, tenant_id: str, bank_account_id: Optional[str]) -> Optional[str]:
    if not bank_account_id:
        return None
    return await db.scalar(select(FinBankAccount.account_head_id).where(FinBankAccount.tenant_id == tenant_id, FinBankAccount.id == bank_account_id))


class _Dates:
    """The date a late entry posts on: its own while that month is open, today when the month is closed (it keeps its date in the narration)."""

    def __init__(self, periods: List[FinPeriod]):
        self.periods = periods
        self.now = today()

    def _period(self, day: datetime.date) -> Optional[FinPeriod]:
        return next((p for p in self.periods if p.start_date <= day <= p.end_date), None)

    def voucher_date(self, day: datetime.date) -> Optional[datetime.date]:
        period = self._period(day)
        if period is None:
            return None
        if period.status == "OPEN":
            return day
        current = self._period(self.now)
        return self.now if current is not None and current.status == "OPEN" else None


async def _dates(db: AsyncSession, tenant_id: str) -> _Dates:
    return _Dates(list((await db.execute(select(FinPeriod).where(FinPeriod.tenant_id == tenant_id))).scalars().all()))


async def post_system_voucher(db: AsyncSession, ctx: FinContext, *, module: str, group: str, fund_id: str, function_id: str,
                              date: datetime.date, narration: str, legs: Dict[Tuple[str, Optional[str]], Decimal],
                              heads: Dict[str, FinAccountHead], source_key: str, reference: Optional[str] = None) -> Optional[FinVoucher]:
    """Writes a posted voucher for entries that were already approved where they happened. None when everything cancels out."""
    lines = [(head_id, ward_id, amount) for (head_id, ward_id), amount in legs.items() if money(amount) != 0]
    if not lines:
        return None
    debit = sum((money(a) for _, _, a in lines if a > 0), ZERO)
    credit = -sum((money(a) for _, _, a in lines if a < 0), ZERO)
    if debit != credit:  # never write a voucher that does not balance
        raise bad_request(f"The {GROUP_NAMES[group]} of {date} do not balance ({debit} against {credit}).")
    kinds = [heads[h].kind for h, _, _ in lines]
    voucher_type = "JOURNAL"
    if group == "COLLECTION" and any(heads[h].kind in CASH_KINDS and a > 0 for h, _, a in lines):
        voucher_type = "RECEIPT"
    elif group == "BANKING" and all(k in CASH_KINDS for k in kinds):
        voucher_type = "CONTRA"
    year = await db.scalar(select(FinYear).where(FinYear.tenant_id == ctx.tenant_id, FinYear.start_date <= date, FinYear.end_date >= date))
    fund = await db.scalar(select(FinFund).where(FinFund.tenant_id == ctx.tenant_id, FinFund.id == fund_id))
    number = await next_number(db, ctx.tenant_id, f"v:{voucher_type}:{fund.code}:{year.code}")
    voucher = FinVoucher(tenant_id=ctx.tenant_id, draft_no=f"D-{await next_number(db, ctx.tenant_id, 'draft'):06d}",
                         voucher_no=voucher_number(voucher_type, fund.code, year.code, number), voucher_type=voucher_type, fund_id=fund_id,
                         voucher_date=date, narration=narration, reference=reference, total=debit, status="POSTED", source_module=module,
                         source_key=source_key, prepared_by=SYSTEM, submitted_at=utcnow(), decided_by=ctx.username, decided_at=utcnow())
    db.add(voucher)
    await db.flush()
    known, codes = await offices(db, ctx.tenant_id), []
    for line_no, (head_id, ward_id, amount) in enumerate(sorted(lines, key=lambda x: (x[2] < 0, heads[x[0]].code, x[1] or "")), start=1):
        row = FinVoucherLine(id=str(uuid.uuid4()), tenant_id=ctx.tenant_id, voucher_id=voucher.id, line_no=line_no, account_head_id=head_id,
                             function_id=function_id, ward_id=ward_id, debit=money(amount) if amount > 0 else ZERO,
                             credit=money(-amount) if amount < 0 else ZERO)
        db.add(row)
        code = line_code(ctx.tenant_id, voucher.id, row.id, {"office_id": known.of_line(head_id, ward_id, date)})
        if code is not None:
            codes.append(code)
    if codes:
        await db.flush()
        db.add_all(codes)
    audit(db, ctx, "VOUCHER_POSTED", "voucher", voucher.id, None, {"voucherNo": voucher.voucher_no, "from": module, "total": float(debit)})
    await db.flush()
    return voucher


def _day(value: datetime.date) -> str:
    return value.strftime("%d %b %Y").lstrip("0")


async def _post_deposits(db: AsyncSession, ctx: FinContext, module: Module, setup: Dict, mapping: Dict, dates: _Dates, begin, run) -> None:
    """Confirmed bank deposits: money moves from cash and cheques in hand to the bank, and the receipts in them are realised."""
    M = module.remittance
    linked = select(FinSourceLink.source_id).where(FinSourceLink.tenant_id == ctx.tenant_id, FinSourceLink.source_type == module.remit_type)
    deposits = (await db.execute(select(M).where(M.tenant_id == ctx.tenant_id, M.status.in_(["CONFIRMED", "MISMATCH"]), M.credit_date >= begin,
                                                 M.credit_date <= today(), M.id.notin_(linked)).order_by(M.credit_date))).scalars().all()
    suspense = mapping["SUSPENSE"]
    for r in deposits:
        chosen = await db.scalar(select(FinRemittanceBank.bank_account_id).where(
            FinRemittanceBank.tenant_id == ctx.tenant_id, FinRemittanceBank.module == module.code, FinRemittanceBank.remittance_id == r.id))
        bank_id = await bank_head(db, ctx.tenant_id, chosen or setup.get("remittanceBankId"))
        date = dates.voucher_date(r.credit_date)
        if bank_id is None or date is None:
            run["problems"].append(f"{module.name} deposit {r.remittance_no}: " +
                                   ("choose the bank account its deposits go to." if bank_id is None else "no open month covers its credit date."))
            continue
        receipts = await module.receipts_of_closes(db, ctx.tenant_id, close_ids_of(r))
        cheques = sum((money(x.amount) for x in receipts if x.payment_mode in ("CHEQUE", "DD")), ZERO)
        online = sum((money(x.amount) for x in receipts if x.payment_mode not in ("CASH", "CHEQUE", "DD")), ZERO)
        cheque_leg = min(money(r.deposited_instruments), cheques)
        online_leg = min(money(r.deposited_instruments) - cheque_leg, online)
        cash_leg, credited = money(r.deposited_cash), money(r.credited_amount or 0)
        returned = [x for x in receipts if x.status == "BOUNCED" and x.payment_mode in ("CHEQUE", "DD") and await db.scalar(
            select(FinSourceLink.id).join(module.ledger, module.ledger.id == FinSourceLink.source_id)
            .where(FinSourceLink.source_type == module.ledger_type, module.ledger.receipt_id == x.id, module.ledger.is_reversal.is_(True)).limit(1))]
        legs: Dict[Tuple[str, Optional[str]], Decimal] = defaultdict(lambda: ZERO)
        used = dict(mapping)
        bank = await db.scalar(select(FinAccountHead).where(FinAccountHead.id == bank_id))
        used["BANK"] = bank
        problems: List[Tuple[str, str]] = []

        def add(code: str, amount: Decimal):
            if amount == 0:
                return
            head = used.get(code)
            if head is None:
                problems.append((code, str(amount)))
                head = suspense
            legs[(head.id, None)] += amount

        add("BANK", credited)
        add("MODE:CASH", -cash_leg)
        add("MODE:CHEQUE", -cheque_leg)
        add("MODE:ONLINE", -online_leg)
        difference = credited - cash_leg - cheque_leg - online_leg
        add("DEPOSIT_DIFFERENCE", -difference)
        for x in returned:  # the bank took back a cheque the books had already returned to the payer's dues
            add("MODE:CHEQUE", money(x.amount))
            add("BANK", -money(x.amount))
        heads = {h.id: h for h in used.values()}
        voucher = await post_system_voucher(
            db, ctx, module=module.code, group="BANKING", fund_id=setup["fundId"], function_id=setup["functionId"], date=date,
            narration=f"{module.name}: money banked, deposit {r.remittance_no} of {_day(r.deposit_date)}"
                      + ("" if date == r.credit_date else f" (credited {_day(r.credit_date)})"),
            legs=legs, heads=heads, source_key=f"{module.remit_type}:{r.id}", reference=r.challan_no)
        db.add(FinSourceLink(tenant_id=ctx.tenant_id, module=module.code, source_type=module.remit_type, source_id=r.id,
                             voucher_id=voucher.id if voucher else None, entry_date=r.credit_date, group="BANKING", reference=r.remittance_no,
                             description=f"Deposit {r.remittance_no}, challan {r.challan_no}", amount=credited,
                             suspense_json=dumps(problems) if problems else None))
        if voucher:
            for x in receipts:
                if x.status != "VALID" or (x.payment_mode not in ("CASH", "CHEQUE", "DD") and online_leg <= 0):
                    continue
                if not await db.scalar(select(FinRealisation.id).where(FinRealisation.tenant_id == ctx.tenant_id,
                                                                       FinRealisation.module == module.code, FinRealisation.receipt_id == x.id)):
                    db.add(FinRealisation(tenant_id=ctx.tenant_id, module=module.code, receipt_id=x.id, receipt_no=x.receipt_no, amount=x.amount,
                                          realised_on=r.credit_date, via="REMITTANCE", bank_head_id=bank_id, voucher_id=voucher.id))
        run["entries"] += 1
        run["vouchers"] += 1 if voucher else 0
        run["suspense"] += 1 if problems else 0
        await db.flush()


async def _post_entries(db: AsyncSession, ctx: FinContext, module: Module, setup: Dict, mapping: Dict, dates: _Dates, begin, run) -> None:
    entries = await module.pending_entries(db, ctx.tenant_id, begin, today())
    if not entries:
        return
    batches: Dict[Tuple[datetime.date, str, bool], List[Dict]] = defaultdict(list)
    uncovered = set()
    for e in entries:
        date = dates.voucher_date(e["entry_date"])
        if date is None:
            uncovered.add(e["entry_date"])
            continue
        batches[(date, posting_group(e["txn_type"]), date != e["entry_date"])].append(e)
    if uncovered:
        run["problems"].append(f"{module.name}: no open month covers {len(uncovered)} day(s) from {_day(min(uncovered))}. Open the financial year.")
    realised = {r.receipt_id: r for r in (await db.execute(select(FinRealisation).where(
        FinRealisation.tenant_id == ctx.tenant_id, FinRealisation.module == module.code))).scalars().all()}
    bank_heads = {h.id: h for h in (await db.execute(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id,
                                                                                    FinAccountHead.kind.in_(CASH_KINDS)))).scalars().all()}
    suspense = mapping["SUSPENSE"]
    taken_back: Dict[str, FinRealisation] = {}
    for (date, group, late), batch in sorted(batches.items(), key=lambda x: (x[0][0], x[0][1])):
        legs: Dict[Tuple[str, Optional[str]], Decimal] = defaultdict(lambda: ZERO)
        heads: Dict[str, FinAccountHead] = {suspense.id: suspense}
        links = []
        for e in batch:
            back = None
            if group == "COLLECTION" and e["is_reversal"] and e["receipt_id"] in realised:
                back = taken_back.setdefault(e["receipt_id"], realised[e["receipt_id"]])
            problems: List[Tuple[str, str]] = []
            for code, amount in entry_legs(e, banked=back is not None):
                head = bank_heads.get(back.bank_head_id) if code == "BANKED" else mapping.get(code)
                if head is None:
                    problems.append((code, str(amount)))
                    head = suspense
                heads[head.id] = head
                ward = None if head.kind in CASH_KINDS or head.kind == "SUSPENSE" else e["ward_id"]
                legs[(head.id, ward)] += amount
            links.append((e, problems))
        first, last = min(e["entry_date"] for e in batch), max(e["entry_date"] for e in batch)
        narration = f"{module.name}: {GROUP_NAMES[group]}, {_day(date)} ({len(batch)} {'entry' if len(batch) == 1 else 'entries'})"
        if late:
            narration += f", posted late for {_day(first)}" + (f" to {_day(last)}" if last != first else "")
        voucher = await post_system_voucher(
            db, ctx, module=module.code, group=group, fund_id=setup["fundId"], function_id=setup["functionId"], date=date,
            narration=narration, legs=legs, heads=heads, source_key=f"{module.code}:{group}:{date}:{'L' if late else 'D'}:{run['id']}")
        for e, problems in links:
            db.add(FinSourceLink(tenant_id=ctx.tenant_id, module=module.code, source_type=module.ledger_type, source_id=e["source_id"],
                                 voucher_id=voucher.id if voucher else None, entry_date=e["entry_date"], group=group, reference=e["reference"],
                                 description=e["description"], amount=e["amount"], suspense_json=dumps(problems) if problems else None))
            run["suspense"] += 1 if problems else 0
        run["entries"] += len(batch)
        run["vouchers"] += 1 if voucher else 0
        await db.flush()
    # a receipt whose money the bank took back is no longer realised
    for r in taken_back.values():
        await db.delete(r)
    await db.flush()


async def run_postings(db: AsyncSession, ctx: FinContext) -> Dict:
    """Posts everything waiting from the linked modules. Safe to run again at any time."""
    record = FinPostingRun(tenant_id=ctx.tenant_id, run_by=ctx.username)
    db.add(record)
    await db.flush()
    run = {"id": record.id[:8], "entries": 0, "vouchers": 0, "suspense": 0, "problems": []}
    begin = await begin_date(db, ctx.tenant_id)
    if begin is None:
        run["problems"].append("Set the date from which module money reaches the books (Posting setup).")
    else:
        dates = await _dates(db, ctx.tenant_id)
        for module in MODULES.values():
            if not await module.linked(db, ctx.tenant_id):
                continue
            setup = await module_setup(db, ctx.tenant_id, module.code)
            mapping = await head_map(db, ctx.tenant_id, module.code)
            if not setup.get("fundId") or not setup.get("functionId") or "SUSPENSE" not in mapping:
                run["problems"].append(f"{module.name}: choose its fund, function and suspense account under Posting setup.")
                continue
            await _post_deposits(db, ctx, module, setup, mapping, dates, begin, run)
            await _post_entries(db, ctx, module, setup, mapping, dates, begin, run)
    record.entries, record.vouchers, record.suspense_entries = run["entries"], run["vouchers"], run["suspense"]
    record.problems_json = dumps(run["problems"])
    await db.flush()
    return run_dict(record)


def run_dict(r: FinPostingRun) -> Dict:
    return {"id": r.id, "runAt": r.run_at, "runBy": r.run_by, "entries": r.entries, "vouchers": r.vouchers,
            "suspenseEntries": r.suspense_entries, "problems": loads(r.problems_json, [])}


# ------------------------------------------------------------------------------------------------
# API
# ------------------------------------------------------------------------------------------------

@router.post("/postings/run")
async def post_now(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("postings.run")
    result = await run_postings(db, ctx)
    await db.commit()
    return result


@router.get("/postings/setup")
async def posting_setup(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """Where each module's money goes, whether it flows, and what waits."""
    ctx.require("postings.view")
    begin = await begin_date(db, ctx.tenant_id)
    modules = []
    for module in MODULES.values():
        setup = await module_setup(db, ctx.tenant_id, module.code)
        mapping = await head_map(db, ctx.tenant_id, module.code)
        codes = await source_codes(db, ctx.tenant_id, module)
        modules.append({"code": module.code, "name": module.name, "linked": await module.linked(db, ctx.tenant_id),
                        "fundId": setup.get("fundId"), "functionId": setup.get("functionId"),
                        "remittanceBankId": setup.get("remittanceBankId"), "onlineBankId": setup.get("onlineBankId"),
                        "waiting": await module.pending_count(db, ctx.tenant_id, begin) if begin else 0,
                        "unmapped": sum(1 for code, _ in codes if code not in mapping)})
    last = await db.scalar(select(FinPostingRun).where(FinPostingRun.tenant_id == ctx.tenant_id).order_by(FinPostingRun.run_at.desc()).limit(1))
    posted = await db.scalar(select(FinSourceLink.id).where(FinSourceLink.tenant_id == ctx.tenant_id).limit(1))
    suspense_waiting = await db.scalar(select(func.count(FinSourceLink.id)).where(
        FinSourceLink.tenant_id == ctx.tenant_id, FinSourceLink.suspense_json.isnot(None), FinSourceLink.suspense_cleared_by.is_(None))) or 0
    return {"beginDate": begin, "beginFixed": bool(posted), "modules": modules, "suspenseEntries": suspense_waiting,
            "lastRun": run_dict(last) if last else None}


@router.put("/postings/setup")
async def save_setup(payload: PostingSetupIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("postings.setup")
    current = await begin_date(db, ctx.tenant_id)
    if payload.begin_date and payload.begin_date != current:
        if await db.scalar(select(FinSourceLink.id).where(FinSourceLink.tenant_id == ctx.tenant_id).limit(1)):
            raise conflict("Module money has already been posted, so the starting date cannot change.")
        if payload.begin_date > today():
            raise bad_request("The books cannot start in the future.")
        set_setting(db, ctx.tenant_id, "posting.beginDate", payload.begin_date.isoformat(), ctx.username, "Starting date of module postings")
    if payload.module:
        module = module_of(payload.module)
        for value, model, noun in ((payload.fund_id, FinFund, "fund"), (payload.function_id, FinFunction, "function")):
            if not await db.scalar(select(model.id).where(model.tenant_id == ctx.tenant_id, model.id == value)):
                raise bad_request(f"Choose a {noun}.")
        for value in (payload.remittance_bank_id, payload.online_bank_id):
            if value and not await db.scalar(select(FinBankAccount.id).where(FinBankAccount.tenant_id == ctx.tenant_id, FinBankAccount.id == value,
                                                                             FinBankAccount.is_active.is_(True))):
                raise bad_request("Choose a bank account that is in use.")
        everything = await get_setting(db, ctx.tenant_id, "posting.modules")
        everything[module.code] = {"fundId": payload.fund_id, "functionId": payload.function_id,
                                   "remittanceBankId": payload.remittance_bank_id, "onlineBankId": payload.online_bank_id}
        set_setting(db, ctx.tenant_id, "posting.modules", everything, ctx.username, f"Posting setup of {module.name}")
        audit(db, ctx, "POSTING_SETUP", "module", None, None, {"module": module.code, **everything[module.code]})
    await db.commit()
    return {"message": "Saved"}


@router.post("/postings/modules/{code}/link")
async def switch_link(code: str, payload: LinkSwitch, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Lets a module's money flow into the books, or stops it. Nothing already posted changes."""
    ctx.require("postings.setup")
    module = module_of(code)
    await module.set_link(db, ctx.tenant_id, payload.enabled, ctx.username)
    audit(db, ctx, "LINK_SWITCHED", "module", None, None, {"module": module.code, "enabled": payload.enabled})
    await db.commit()
    return {"code": module.code, "linked": payload.enabled}


@router.get("/postings/map")
async def list_map(module: str = Query(...), search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                   ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The module's accounts and cases with the Finance account each goes to (a short list built from settings, then paged)."""
    ctx.require("postings.view")
    m = module_of(module)
    mapping = await head_map(db, ctx.tenant_id, m.code)
    rows = [{"sourceCode": code, "label": label,
             "accountHeadId": mapping[code].id if code in mapping else None,
             "accountCode": mapping[code].code if code in mapping else None,
             "accountName": mapping[code].name if code in mapping else None} for code, label in await source_codes(db, ctx.tenant_id, m)]
    if search and search.strip():
        s = search.strip().lower()
        rows = [r for r in rows if s in r["label"].lower() or s in (r["accountName"] or "").lower() or s in (r["accountCode"] or "")]
    return page(rows[skip:skip + limit], len(rows), skip, limit)


async def set_mapping(db: AsyncSession, ctx: FinContext, module_code: str, source_code: str, head: FinAccountHead) -> None:
    row = await db.scalar(select(FinHeadMap).where(FinHeadMap.tenant_id == ctx.tenant_id, FinHeadMap.module == module_code,
                                                   FinHeadMap.source_code == source_code))
    if row is None:
        db.add(FinHeadMap(tenant_id=ctx.tenant_id, module=module_code, source_code=source_code, account_head_id=head.id, changed_by=ctx.username))
    else:
        row.account_head_id, row.changed_by, row.changed_at = head.id, ctx.username, utcnow()


@router.put("/postings/map")
async def change_map(payload: MapIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    ctx.require("postings.setup")
    module = module_of(payload.module)
    codes = dict(await source_codes(db, ctx.tenant_id, module))
    if payload.source_code not in codes:
        raise not_found("The module has no such account or case.")
    head = await db.scalar(select(FinAccountHead).where(FinAccountHead.tenant_id == ctx.tenant_id, FinAccountHead.id == payload.account_head_id))
    if head is None or not head.is_active or not head.is_posting:
        raise bad_request("Choose an account that is in use and takes entries.")
    if payload.source_code.startswith("MODE:") and head.kind not in CASH_KINDS:
        raise bad_request("Money collected must go to a cash, cheque, online or bank account.")
    if payload.source_code == "SUSPENSE" and head.kind != "SUSPENSE":
        raise bad_request("Choose an account marked as suspense in the chart.")
    await set_mapping(db, ctx, module.code, payload.source_code, head)
    audit(db, ctx, "MAPPING_CHANGED", "module", None, None, {"module": module.code, "source": payload.source_code, "account": head.code})
    await db.commit()
    return {"message": "Saved"}


@router.get("/postings/runs")
async def list_runs(search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                    ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("postings.view")
    stmt = select(FinPostingRun).where(FinPostingRun.tenant_id == ctx.tenant_id)
    if search and search.strip():
        stmt = stmt.where(FinPostingRun.run_by.ilike(f"%{search.strip()}%"))
    rows, total = await paginate(db, stmt.order_by(FinPostingRun.run_at.desc()), skip, limit)
    return page([run_dict(r) for (r,) in rows], total, skip, limit)


def _entry(link: FinSourceLink) -> Dict:
    return {"id": link.id, "module": link.module, "entryDate": link.entry_date, "group": link.group, "reference": link.reference,
            "description": link.description, "amount": float(link.amount), "voucherId": link.voucher_id,
            "suspense": [{"sourceCode": c, "amount": float(Decimal(a))} for c, a in loads(link.suspense_json, [])]}


def _search_links(stmt, search: Optional[str]):
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(FinSourceLink.reference.ilike(like), FinSourceLink.description.ilike(like)))
    return stmt


@router.get("/postings/exceptions")
async def list_exceptions(module: Optional[str] = Query(None), search: Optional[str] = Query(None), skip: int = Query(0, ge=0),
                          limit: int = Query(50, ge=1, le=100), ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """Entries sitting in suspense, with what could not be mapped."""
    ctx.require("postings.view")
    stmt = select(FinSourceLink).where(FinSourceLink.tenant_id == ctx.tenant_id, FinSourceLink.suspense_json.isnot(None),
                                       FinSourceLink.suspense_cleared_by.is_(None))
    if module:
        stmt = stmt.where(FinSourceLink.module == module_of(module).code)
    rows, total = await paginate(db, _search_links(stmt, search).order_by(FinSourceLink.entry_date.desc()), skip, limit)
    return page([_entry(r) for (r,) in rows], total, skip, limit)


@router.post("/postings/exceptions/clear")
async def clear_suspense(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Moves entries out of suspense for every account or case that has been mapped since they were posted."""
    ctx.require("postings.run")
    dates = await _dates(db, ctx.tenant_id)
    date = dates.voucher_date(today())
    if date is None:
        raise bad_request("No open month covers today. Open the financial year.")
    cleared, vouchers = 0, []
    for module in MODULES.values():
        setup = await module_setup(db, ctx.tenant_id, module.code)
        mapping = await head_map(db, ctx.tenant_id, module.code)
        if "SUSPENSE" not in mapping or not setup.get("fundId"):
            continue
        suspense = mapping["SUSPENSE"]
        links = (await db.execute(select(FinSourceLink).where(
            FinSourceLink.tenant_id == ctx.tenant_id, FinSourceLink.module == module.code, FinSourceLink.suspense_json.isnot(None),
            FinSourceLink.suspense_cleared_by.is_(None)).with_for_update())).scalars().all()
        ready = [(link, items) for link in links for items in [loads(link.suspense_json, [])] if items and all(c in mapping and c != "SUSPENSE" for c, _ in items)]
        if not ready:
            continue
        legs: Dict[Tuple[str, Optional[str]], Decimal] = defaultdict(lambda: ZERO)
        heads = {suspense.id: suspense}
        for _, items in ready:
            for code, amount in items:
                head = mapping[code]
                heads[head.id] = head
                legs[(head.id, None)] += Decimal(amount)
                legs[(suspense.id, None)] -= Decimal(amount)
        voucher = await post_system_voucher(
            db, ctx, module=module.code, group="SUSPENSE", fund_id=setup["fundId"], function_id=setup["functionId"], date=date,
            narration=f"{module.name}: {len(ready)} entries moved out of suspense", legs=legs, heads=heads,
            source_key=f"{module.code}:SUSPENSE:{await next_number(db, ctx.tenant_id, 'suspense-clear')}")
        for link, _ in ready:
            link.suspense_cleared_by = voucher.id if voucher else "none"
        cleared += len(ready)
        if voucher:
            vouchers.append(voucher.voucher_no)
    await db.commit()
    return {"cleared": cleared, "vouchers": vouchers}


@router.get("/postings/control")
async def control_check(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """
    The daily control: for every account that carries a module balance, what the modules hold against what the books hold.
    The difference should be only what is waiting to be posted. One row per account (a short list set by the mapping).
    """
    ctx.require("postings.view")
    begin = await begin_date(db, ctx.tenant_id)
    rows: Dict[str, Dict] = {}
    suspense_heads = set()
    for module in MODULES.values():
        mapping = await head_map(db, ctx.tenant_id, module.code)
        if "SUSPENSE" in mapping:
            suspense_heads.add(mapping["SUSPENSE"].id)
        held = await module.bucket_balances(db, ctx.tenant_id)
        waiting = await module.bucket_balances(db, ctx.tenant_id, unposted_from=begin) if begin else held
        for code in BALANCE_CODES:
            head = mapping.get(code)
            bucket = code.split(":")[1]
            if head is None or (bucket not in held and bucket not in waiting):
                continue
            row = rows.setdefault(head.id, {"accountHeadId": head.id, "accountCode": head.code, "accountName": head.name,
                                            "modules": [], "module": ZERO, "waiting": ZERO})
            if module.name not in row["modules"]:
                row["modules"].append(module.name)
            row["module"] += held.get(bucket, ZERO)
            row["waiting"] += waiting.get(bucket, ZERO)

    async def books(head_id: str) -> Decimal:
        return money(await db.scalar(select(func.coalesce(func.sum(FinVoucherLine.debit - FinVoucherLine.credit), 0))
                                     .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                                     .where(FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucherLine.account_head_id == head_id,
                                            FinVoucher.status == "POSTED")) or 0)

    out = []
    for head_id, row in rows.items():
        in_books = await books(head_id)
        difference = in_books - (row["module"] - row["waiting"])
        out.append({**row, "module": float(row["module"]), "waiting": float(row["waiting"]), "books": float(in_books),
                    "difference": float(difference), "agrees": difference == 0})
    suspense = ZERO
    for head_id in suspense_heads:
        suspense += await books(head_id)
    out.sort(key=lambda r: r["accountCode"])
    return {"beginDate": begin, "rows": out, "suspense": float(suspense), "agrees": all(r["agrees"] for r in out)}


@router.get("/vouchers/{voucher_id}/sources")
async def voucher_sources(voucher_id: str, search: Optional[str] = Query(None), skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                          ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """Drill-down: the module records behind an automatic voucher."""
    ctx.require("voucher.view")
    if not await db.scalar(select(FinVoucher.id).where(FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.id == voucher_id)):
        raise not_found("This voucher was not found.")
    stmt = select(FinSourceLink).where(FinSourceLink.tenant_id == ctx.tenant_id, FinSourceLink.voucher_id == voucher_id)
    rows, total = await paginate(db, _search_links(stmt, search).order_by(FinSourceLink.entry_date, FinSourceLink.reference), skip, limit)
    return page([_entry(r) for (r,) in rows], total, skip, limit)
