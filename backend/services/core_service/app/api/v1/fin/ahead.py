"""
Money ahead, for the Finance home: what was held in cash and at banks each day, and what is expected to come in and go out
over the next months, so the home page can draw one line from the past into the future and answer "how much will be left?".

The graph is a plan, not a forecast (rules in app/core/fin_ahead.py). Everything is read from the books and the registers as
they stand: nothing here posts. Leaving a payment out, moving it or trying a new one happens in the browser and is not saved.
Money can also be shown as free to use only: the city chooses which funds are free (a setting), and money in a grant's bank
account or a bond's ring-fenced accounts is never free.
"""
import datetime
import re
from decimal import Decimal
from typing import Dict, List, Optional, Set

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fin_ahead import (
    INCOME_MONTHS, USUAL_MONTHS, ZERO, add_months, average_month, collections_ahead, complete_months, daily_balances,
    default_safety_line, expected_date, horizons, month_key, month_start, repeat_monthly, usual_costs,
)
from app.core.fin_calc import CASH_KINDS
from app.core.module_kit import bad_request, today
from app.core.ptx_calc import money
from app.db.fin_models import (
    FinAccountHead, FinAdvance, FinAuditPara, FinBankAccount, FinBill, FinBond, FinBondDue, FinCovenant, FinFund, FinGrant,
    FinInvestment, FinInvestmentReceipt, FinLoan, FinLoanDue, FinPayment, FinPaymentItem, FinPayrollRun, FinPeriod, FinRating,
    FinRatingQuery, FinVendor, FinVoucher, FinVoucherLine,
)
from app.db.session import get_read_db, get_write_db
from app.schemas.fin import AheadSetupIn
from .common import FinContext, audit, fin_context, get_setting, set_setting
from .links import state_of, vouchers_by_id
from .payments import LIVE, WAITING
from .posting import module_setup
from .sources import MODULES

router = APIRouter()
COMING_DAYS = 60  # dates shown as "coming up" this far ahead
# what each kind of payable is called when it is expected to leave, and whether its date may be moved in a trial
PAYABLE = {
    "BILL": ("Bill", False), "ADVANCE": ("Advance", False), "REFUND": ("Refund", False), "SALARY": ("Salaries passed", True),
    "DEDUCTION": ("Deductions to remit", True), "PAYDED": ("Pay deductions to remit", True), "GSTTAX": ("GST to pay", True),
}
# many small amounts, shown as one line per date: what it is called, its short name, and what each amount is
GROUPED = {"SALARY": ("Salaries passed", "Salaries", "employees"), "DEDUCTION": ("Deductions to remit", "Deductions", "amounts"),
           "PAYDED": ("Pay deductions to remit", "Pay deductions", "amounts"), "GSTTAX": ("GST to pay", "GST", "amounts")}


LINKING = {"and", "of", "for", "to", "the", "in", "on", "&"}


def brief(text: str, words: int = 2, chars: int = 15) -> str:
    """A name short enough for one line of a month column: the part before a comma or bracket, at most two words, without a
    dangling "and" or "of" ("Salaries and wages" -> "Salaries", "Sri Balaji Constructions" -> "Sri Balaji")."""
    head = re.split(r"[,(]", text or "")[0].strip()
    kept: List[str] = []
    for word in head.split()[:words]:
        if kept and len(" ".join(kept + [word])) > chars:
            break
        kept.append(word)
    while len(kept) > 1 and kept[-1].lower() in LINKING:
        kept.pop()
    return " ".join(kept) or (text or "")[:chars]


def _event(id_: str, on: datetime.date, what: str, who: str, amount: Decimal, group: str, fixed: bool, tied: bool, section: str,
           head: Optional[str] = None, short: Optional[str] = None) -> Dict:
    out = {"id": id_, "date": on, "what": what, "short": short or brief(what), "who": who, "amount": float(money(amount)),
           "group": group, "fixed": fixed, "tied": tied, "section": section}
    if head:
        out["head"] = head  # what paying it clears, so a usual monthly cost is not counted twice
    return out


def _day(d: datetime.date) -> str:
    return f"{d.day} {d:%b %Y}"


async def _setup(db: AsyncSession, ctx: FinContext) -> Dict:
    return {"freeFundIds": [], "safetyLine": None, "payWithinDays": 7, **(await get_setting(db, ctx.tenant_id, "ahead.setup") or {})}


async def _tied_heads(db: AsyncSession, ctx: FinContext, free_funds: Set[str]) -> Set[str]:
    """Cash and bank accounts whose money is not free to use: a grant's account, a bond's ring-fenced accounts, and any bank
    account of a fund the city has not marked free."""
    banks = (await db.execute(select(FinBankAccount).where(FinBankAccount.tenant_id == ctx.tenant_id))).scalars().all()
    by_id = {b.id: b.account_head_id for b in banks}
    tied = {b.account_head_id for b in banks if free_funds and b.fund_id not in free_funds}
    for (bank_id,) in (await db.execute(select(FinGrant.bank_account_id).where(FinGrant.tenant_id == ctx.tenant_id,
                                                                                 FinGrant.status == "ACTIVE"))).all():
        tied.add(by_id.get(bank_id))
    bonds = (await db.execute(select(FinBond).where(FinBond.tenant_id == ctx.tenant_id, FinBond.status == "ISSUED"))).scalars().all()
    for b in bonds:
        tied.update(by_id.get(x) for x in (b.proceeds_bank_id, b.escrow_bank_id, b.interest_bank_id, b.reserve_bank_id, b.sinking_bank_id))
    tied.discard(None)
    return tied


async def _history(db: AsyncSession, ctx: FinContext, cash: Set[str], tied: Set[str], start: datetime.date, now: datetime.date,
                   free_ready: bool) -> Dict:
    base = [FinVoucherLine.tenant_id == ctx.tenant_id, FinVoucher.status == "POSTED", FinVoucherLine.account_head_id.in_(cash or [""])]
    net = func.sum(FinVoucherLine.debit - FinVoucherLine.credit)
    before = (await db.execute(select(FinVoucherLine.account_head_id, net).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                               .where(*base, FinVoucher.voucher_date < start).group_by(FinVoucherLine.account_head_id))).all()
    daily = (await db.execute(select(FinVoucher.voucher_date, FinVoucherLine.account_head_id, net)
                              .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                              .where(*base, FinVoucher.voucher_date >= start, FinVoucher.voucher_date <= now)
                              .group_by(FinVoucher.voucher_date, FinVoucherLine.account_head_id))).all()
    all_moves: Dict[datetime.date, Decimal] = {}
    free_moves: Dict[datetime.date, Decimal] = {}
    for day, head, value in daily:
        all_moves[day] = all_moves.get(day, ZERO) + money(value)
        if head not in tied:
            free_moves[day] = free_moves.get(day, ZERO) + money(value)
    opening_all = sum((money(v) for _, v in before), ZERO)
    opening_free = sum((money(v) for h, v in before if h not in tied), ZERO)
    # what came in and went out each day, leaving out transfers between the city's own accounts and opening balances
    flows = (await db.execute(select(FinVoucher.voucher_date, func.sum(FinVoucherLine.debit), func.sum(FinVoucherLine.credit))
                              .join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
                              .where(*base, FinVoucher.voucher_date >= start, FinVoucher.voucher_date <= now,
                                     FinVoucher.voucher_type.notin_(("CONTRA", "OPENING")))
                              .group_by(FinVoucher.voucher_date))).all()
    came = {d: money(i) for d, i, _ in flows}
    went = {d: money(o) for d, _, o in flows}
    span = [start + datetime.timedelta(days=n) for n in range((now - start).days + 1)]
    out = {"from": start, "all": daily_balances(opening_all, all_moves, start, now), "free": None,
           "cameIn": [float(came.get(d, ZERO)) for d in span], "wentOut": [float(went.get(d, ZERO)) for d in span]}
    if free_ready:
        out["free"] = daily_balances(opening_free, free_moves, start, now)
    return out


async def _approved(db: AsyncSession, ctx: FinContext, now: datetime.date, end: datetime.date, within: int, tied_fund) -> List[Dict]:
    """Money already approved or contracted that has not left: payables not yet on a payment order, payment orders still
    with the bank, loan and bond instalments, and deposits that mature (money in)."""
    out: List[Dict] = []
    grouped: Dict[tuple, Dict] = {}
    for kind, (label, fixed) in PAYABLE.items():
        if kind not in WAITING:
            continue
        rows, _ = await WAITING[kind](db, ctx, None, None, 0, 1000)
        for x in rows:
            on = expected_date(now, x["date"] if x["date"] > now else None, within)
            if on > end:
                continue
            tied = tied_fund(x["fund"].id)
            if kind in GROUPED:
                g = grouped.setdefault((kind, on, tied), {"amount": ZERO, "count": 0, "payees": [], "head": x.get("headId")})
                g["amount"] += money(x["amount"])
                g["count"] += 1
                g["payees"].append(x["payee"])
                continue
            if kind == "BILL":
                out.append(_event(f"{kind}:{x['refId']}", on, x["payee"], f"Bill {x['reference']}, passed", -money(x["amount"]), "due", fixed,
                                  tied, "payments", x.get("headId")))
            else:
                out.append(_event(f"{kind}:{x['refId']}", on, f"{label} to {x['payee']}", x["reference"], -money(x["amount"]), "due", fixed,
                                  tied, "payments", x.get("headId"), label))
    for (kind, on, tied), g in grouped.items():
        title, short, unit = GROUPED[kind]
        names = sorted(set(g["payees"]))
        who = f"{g['count']} {unit}" if kind == "SALARY" else ", ".join(names[:2]) + (f" and {len(names) - 2} more" if len(names) > 2 else "")
        what = title + (f", {g['count']} {unit}" if g["count"] > 1 and kind != "SALARY" else "")
        out.append(_event(f"{kind}:{on.isoformat()}:{int(tied)}", on, what, who, -g["amount"], "due", True, tied, "payments", g["head"], short))

    # payment orders prepared or with the bank: their items have not been paid yet
    orders = (await db.execute(select(FinPayment, func.sum(FinPaymentItem.amount)).join(FinPaymentItem, FinPaymentItem.payment_id == FinPayment.id)
                               .where(FinPayment.tenant_id == ctx.tenant_id, FinPayment.status.in_(("PREPARED", "APPROVED")),
                                      FinPaymentItem.status == "PENDING", FinPaymentItem.kind.notin_(("LOANPRIN", "LOANINT", "BONDPRIN", "BONDINT")))
                               .group_by(FinPayment.id))).all()
    for p, amount in orders:
        on = expected_date(now, None, 1 if p.status == "APPROVED" else within)
        if on <= end:
            out.append(_event(f"PO:{p.id}", on, f"Payment order {p.payment_no}", p.narration, -money(amount), "due", False,
                              tied_fund(p.fund_id), "payments", short="Payment order"))

    # loan and bond instalments, including those already on a payment order but not yet paid
    taken = {(i.ref_id, i.kind) for i in (await db.execute(select(FinPaymentItem).where(
        FinPaymentItem.tenant_id == ctx.tenant_id, FinPaymentItem.kind.in_(("LOANPRIN", "LOANINT", "BONDPRIN", "BONDINT")),
        FinPaymentItem.status == "PAID"))).scalars().all()}
    loans = (await db.execute(select(FinLoanDue, FinLoan).join(FinLoan, FinLoan.id == FinLoanDue.loan_id)
                              .where(FinLoanDue.tenant_id == ctx.tenant_id, FinLoanDue.due_on <= end))).all()
    loan_vouchers = await vouchers_by_id(db, [loan.voucher_id for _, loan in loans])
    for due, loan in loans:
        if state_of(loan_vouchers.get(loan.voucher_id)) != "posted":
            continue
        amount = (ZERO if (due.id, "LOANPRIN") in taken else due.principal) + (ZERO if (due.id, "LOANINT") in taken else due.interest)
        if amount > 0:
            out.append(_event(f"LOAN:{due.id}", expected_date(now, due.due_on, 1), "Loan instalment", f"{loan.lender}, {loan.loan_no}",
                              -amount, "due", True, tied_fund(loan.fund_id), "borrowings", short="Loan"))
    bonds = (await db.execute(select(FinBondDue, FinBond).join(FinBond, FinBond.id == FinBondDue.bond_id)
                              .where(FinBondDue.tenant_id == ctx.tenant_id, FinBond.status == "ISSUED", FinBondDue.due_on <= end))).all()
    bond_vouchers = await vouchers_by_id(db, [bond.voucher_id for _, bond in bonds])
    for due, bond in bonds:
        if state_of(bond_vouchers.get(bond.voucher_id)) != "posted":
            continue
        principal = ZERO if (due.id, "BONDPRIN") in taken else due.principal
        interest = ZERO if (due.id, "BONDINT") in taken else due.interest
        if principal + interest > 0:
            what = "Bond interest" if not principal else "Bond interest and redemption" if interest else "Bond redemption"
            out.append(_event(f"BOND:{due.id}", expected_date(now, due.due_on, 1), what, f"{bond.name}, to {bond.trustee}",
                              -(principal + interest), "due", True, True, "bonds", short="Bond"))

    # deposits that mature come back as money in (the principal; interest is not counted)
    received = select(FinInvestmentReceipt.investment_id).where(FinInvestmentReceipt.tenant_id == ctx.tenant_id, FinInvestmentReceipt.principal > 0)
    investments = (await db.execute(select(FinInvestment).where(FinInvestment.tenant_id == ctx.tenant_id, FinInvestment.matures_on > now,
                                                                FinInvestment.matures_on <= end, FinInvestment.id.notin_(received)))).scalars().all()
    invested = await vouchers_by_id(db, [x.voucher_id for x in investments])
    for x in investments:
        if state_of(invested.get(x.voucher_id)) == "posted":
            out.append(_event(f"INV:{x.id}", x.matures_on, "Deposit matures", f"{x.institution}, {x.investment_no}", x.amount, "income",
                              True, tied_fund(x.fund_id), "borrowings", short="Deposit"))
    return out


async def _waiting(db: AsyncSession, ctx: FinContext, now: datetime.date, end: datetime.date, within: int, tied_fund, cash: Set[str]) -> List[Dict]:
    """Money that will leave if what waits for approval is approved."""
    on = expected_date(now, None, within + 1)
    if on > end:
        return []
    out = []
    bills = (await db.execute(select(FinBill, FinVendor.name).join(FinVendor, FinVendor.id == FinBill.vendor_id)
                              .where(FinBill.tenant_id == ctx.tenant_id, FinBill.status == "SUBMITTED", FinBill.net > 0))).all()
    for b, vendor in bills:
        out.append(_event(f"WBILL:{b.id}", on, vendor, f"Bill {b.bill_no}, in pre-audit", -b.net, "waiting", False, tied_fund(b.fund_id), "bills"))
    runs = (await db.execute(select(FinPayrollRun).where(FinPayrollRun.tenant_id == ctx.tenant_id, FinPayrollRun.status == "SUBMITTED"))).scalars().all()
    for r in runs:
        out.append(_event(f"WPAY:{r.id}", on, f"Pay run {r.run_no}, to be passed", f"{r.employees} employees, with deductions",
                          -(r.earnings + r.employer), "waiting", True, tied_fund(r.fund_id), "payroll", short="Pay run"))
    advances = (await db.execute(select(FinAdvance, FinVendor.name).join(FinVendor, FinVendor.id == FinAdvance.vendor_id)
                                 .where(FinAdvance.tenant_id == ctx.tenant_id, FinAdvance.status == "REQUESTED"))).all()
    for a, vendor in advances:
        out.append(_event(f"WADV:{a.id}", on, f"Advance to {vendor}", f"Advance {a.number}, to be approved", -a.amount, "waiting", False,
                          tied_fund(a.fund_id), "advances", short="Advance"))
    paid_out = func.sum(FinVoucherLine.credit - FinVoucherLine.debit)
    vouchers = (await db.execute(select(FinVoucher, paid_out).join(FinVoucherLine, FinVoucherLine.voucher_id == FinVoucher.id)
                                 .where(FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.status == "SUBMITTED", FinVoucher.voucher_type == "PAYMENT",
                                        FinVoucherLine.account_head_id.in_(cash or [""]))
                                 .group_by(FinVoucher.id))).all()
    for v, amount in vouchers:
        if money(amount) > 0:
            out.append(_event(f"WVOU:{v.id}", on, v.narration[:80], f"Voucher {v.draft_no}, to be approved", -money(amount), "waiting", False,
                              tied_fund(v.fund_id), "approvals"))
    return out


async def _usual(db: AsyncSession, ctx: FinContext, now: datetime.date, end: datetime.date, cash: Set[str], tied: Set[str],
                 approved: List[Dict]) -> List[Dict]:
    """Costs paid every month: expected again at the middle amount, around the usual day."""
    months = complete_months(now, USUAL_MONTHS)
    since = add_months(month_start(now), -USUAL_MONTHS)
    payroll = await get_setting(db, ctx.tenant_id, "payroll.setup") or {}
    salary_payable = payroll.get("salaryPayableHeadId")
    vouchers = (await db.execute(select(FinVoucher).where(
        FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.status == "POSTED", FinVoucher.voucher_type == "PAYMENT",
        FinVoucher.voucher_date >= since, FinVoucher.voucher_date <= now, FinVoucher.reversed_by_id.is_(None),
        FinVoucher.reversal_of_id.is_(None)))).scalars().all()
    by_id = {v.id: v for v in vouchers}
    lines = (await db.execute(select(FinVoucherLine, FinAccountHead).join(FinAccountHead, FinAccountHead.id == FinVoucherLine.account_head_id)
                              .where(FinVoucherLine.voucher_id.in_(list(by_id) or [""])))).all()
    per_voucher: Dict[str, Dict] = {}
    for line, head in lines:
        v = per_voucher.setdefault(line.voucher_id, {"out": ZERO, "from_tied": True, "costs": {}})
        if head.id in cash:
            v["out"] += line.credit - line.debit
            if line.credit > 0 and head.id not in tied:
                v["from_tied"] = False
        elif line.debit > 0 and (head.head_type == "EXPENSE" or head.id == salary_payable):
            v["costs"][head.id] = v["costs"].get(head.id, ZERO) + line.debit
    payments, names, tied_heads, this_month = [], {}, {}, set()
    heads = {head.id: head for _, head in lines}
    for voucher_id, v in per_voucher.items():
        spent = sum(v["costs"].values(), ZERO)
        if v["out"] <= 0 or spent <= 0:
            continue
        day = by_id[voucher_id].voucher_date
        for head_id, debit in v["costs"].items():
            payments.append((head_id, day, money(v["out"] * debit / spent)))
            names[head_id] = heads[head_id].name
            tied_heads[head_id] = v["from_tied"]
            if month_key(day) == month_key(now):
                this_month.add(head_id)
    out = []
    for head_id, p in usual_costs(payments, months).items():
        skip = {month_key(now)} if head_id in this_month else set()
        skip |= {e["date"].strftime("%Y-%m") for e in approved if e.get("head") == head_id}
        for on in repeat_monthly(now, end, p["day"], skip):
            out.append(_event(f"USUAL:{head_id}:{month_key(on)}", on, names[head_id], f"Paid around the {_ordinal(p['day'])} of each month",
                              -p["amount"], "usual", True, tied_heads[head_id], "cashbook"))
    return out


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


async def _income(db: AsyncSession, ctx: FinContext, now: datetime.date, end: datetime.date, cash: Set[str], tied_fund) -> List[Dict]:
    """Each module's collections: its average month, counted in the middle of each month ahead."""
    out = []
    for module in MODULES.values():
        rows = (await db.execute(select(FinVoucher.voucher_date, func.sum(FinVoucherLine.debit - FinVoucherLine.credit))
                                 .join(FinVoucherLine, FinVoucherLine.voucher_id == FinVoucher.id)
                                 .where(FinVoucher.tenant_id == ctx.tenant_id, FinVoucher.status == "POSTED", FinVoucher.source_module == module.code,
                                        FinVoucherLine.account_head_id.in_(cash or [""]), FinVoucher.voucher_date < month_start(now))
                                 .group_by(FinVoucher.voucher_date))).all()
        if not rows:
            continue
        totals: Dict[str, Decimal] = {}
        for day, value in rows:
            totals[month_key(day)] = totals.get(month_key(day), ZERO) + money(value)
        months = complete_months(now, INCOME_MONTHS, since=min(d for d, _ in rows))
        monthly = average_month(totals, months)
        fund = (await module_setup(db, ctx.tenant_id, module.code)).get("fundId")
        for on, amount in collections_ahead(now, end, monthly):
            out.append(_event(f"IN:{module.code}:{month_key(on)}", on, f"{module.name} collections",
                              f"Average month of the last {len(months)}" if len(months) > 1 else "As last month",
                              amount, "income", False, tied_fund(fund), "postings", short=module.name))
    return out


async def _dates(db: AsyncSession, ctx: FinContext, now: datetime.date) -> List[Dict]:
    """What is late, and what falls due in the coming weeks, across the registers this person may see."""
    soon = now + datetime.timedelta(days=COMING_DAYS)
    out: List[Dict] = []

    def add(on: datetime.date, what: str, who: str, section: str, amount: Optional[Decimal] = None):
        out.append({"date": on, "what": what, "who": who, "section": section, "late": on < now,
                    "amount": float(money(amount)) if amount is not None else None})

    if ctx.can("close.view"):
        periods = (await db.execute(select(FinPeriod).where(FinPeriod.tenant_id == ctx.tenant_id, FinPeriod.status == "OPEN",
                                                            FinPeriod.end_date < now).order_by(FinPeriod.month))).scalars().all()
        for p in periods:
            by = p.end_date + datetime.timedelta(days=7)  # a month should be closed by the 7th of the next one (FIN-F23)
            if by <= soon:
                add(by, f"Close {p.start_date:%B %Y}", "Month-end checks and close", "closing")
    if ctx.can("audit.view"):
        paras = (await db.execute(select(FinAuditPara).where(FinAuditPara.tenant_id == ctx.tenant_id, FinAuditPara.status == "OPEN",
                                                             FinAuditPara.reply_due.isnot(None), FinAuditPara.reply_due <= soon))).scalars().all()
        for a in paras:
            add(a.reply_due, f"Reply to audit query {a.number}", a.title, "audit")
    if ctx.can("treasury.view"):
        paid = {(i.ref_id, i.kind) for i in (await db.execute(select(FinPaymentItem).where(
            FinPaymentItem.tenant_id == ctx.tenant_id, FinPaymentItem.kind.in_(("LOANPRIN", "LOANINT")),
            FinPaymentItem.status.in_(LIVE)))).scalars().all()}
        for due, loan in (await db.execute(select(FinLoanDue, FinLoan).join(FinLoan, FinLoan.id == FinLoanDue.loan_id)
                                           .where(FinLoanDue.tenant_id == ctx.tenant_id, FinLoanDue.due_on <= soon))).all():
            left = (ZERO if (due.id, "LOANPRIN") in paid else due.principal) + (ZERO if (due.id, "LOANINT") in paid else due.interest)
            if left > 0:
                add(due.due_on, "Loan instalment", loan.lender, "borrowings", left)
        received = select(FinInvestmentReceipt.investment_id).where(FinInvestmentReceipt.principal > 0)
        for x in (await db.execute(select(FinInvestment).where(FinInvestment.tenant_id == ctx.tenant_id, FinInvestment.matures_on <= soon,
                                                               FinInvestment.matures_on >= now, FinInvestment.id.notin_(received)))).scalars().all():
            add(x.matures_on, "Deposit matures", x.institution, "borrowings", x.amount)
    if ctx.can("bonds.view"):
        for c, bond in (await db.execute(select(FinCovenant, FinBond).join(FinBond, FinBond.id == FinCovenant.bond_id)
                                         .where(FinCovenant.tenant_id == ctx.tenant_id, FinCovenant.done_on.is_(None),
                                                FinCovenant.due_on <= soon))).all():
            add(c.due_on, c.title, c.to_whom or bond.name, "bonds")
    if ctx.can("rating.view"):
        for q in (await db.execute(select(FinRatingQuery).join(FinRating, FinRating.id == FinRatingQuery.rating_id)
                                   .where(FinRatingQuery.tenant_id == ctx.tenant_id, FinRatingQuery.answered_on.is_(None),
                                          FinRatingQuery.due_on.isnot(None), FinRatingQuery.due_on <= soon))).scalars().all():
            add(q.due_on, "Answer the rating agency", q.question[:90], "rating")
    out.sort(key=lambda x: (not x["late"], x["date"], x["what"]))
    return out[:30]


@router.get("/ahead")
async def money_ahead(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    """The balance line for the home page: what was held each day, and what is expected from tomorrow on."""
    ctx.require("cashbook.view")
    now = today()
    setup = await _setup(db, ctx)
    free_funds = set(setup.get("freeFundIds") or [])
    free_ready = bool(free_funds)
    within = int(setup.get("payWithinDays") or 7)
    spans = horizons(now)
    start, end = min(h["from"] for h in spans), max(h["to"] for h in spans)

    cash = set((await db.execute(select(FinAccountHead.id).where(FinAccountHead.tenant_id == ctx.tenant_id,
                                                                 FinAccountHead.kind.in_(CASH_KINDS)))).scalars().all())
    tied = await _tied_heads(db, ctx, free_funds)

    def tied_fund(fund_id: Optional[str]) -> bool:
        return free_ready and bool(fund_id) and fund_id not in free_funds

    history = await _history(db, ctx, cash, tied, start, now, free_ready)
    approved = await _approved(db, ctx, now, end, within, tied_fund)
    usual = await _usual(db, ctx, now, end, cash, tied, approved)
    events = approved + await _waiting(db, ctx, now, end, within, tied_fund, cash) + usual + await _income(db, ctx, now, end, cash, tied_fund)
    events.sort(key=lambda e: (e["date"], e["amount"]))
    for e in events:
        e.pop("head", None)
    one_month = sum((-Decimal(str(e["amount"])) for e in usual if e["date"].strftime("%Y-%m") == month_key(add_months(now, 1))), ZERO)
    chosen = setup.get("safetyLine")
    held_tied = ZERO
    if free_ready:
        held_tied = money(Decimal(str(history["all"][-1])) - Decimal(str(history["free"][-1])))
    return {
        "today": now, "horizons": spans, "history": history, "events": events, "dates": await _dates(db, ctx, now),
        "freeReady": free_ready, "tiedToday": float(held_tied), "payWithinDays": within,
        "safetyLine": float(chosen) if chosen is not None else float(default_safety_line(one_month)),
        "safetyLineChosen": chosen is not None, "canSetUp": ctx.can("masters.manage"),
    }


@router.get("/ahead/setup")
async def ahead_setup(ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_read_db)):
    ctx.require("cashbook.view")
    setup = await _setup(db, ctx)
    funds = (await db.execute(select(FinFund).where(FinFund.tenant_id == ctx.tenant_id, FinFund.is_active.is_(True))
                              .order_by(FinFund.code))).scalars().all()
    return {**setup, "funds": [{"id": f.id, "code": f.code, "name": f.name} for f in funds]}


@router.put("/ahead/setup")
async def save_ahead_setup(payload: AheadSetupIn, ctx: FinContext = Depends(fin_context), db: AsyncSession = Depends(get_write_db)):
    """Which funds hold money free to use, and below what balance the home page warns."""
    ctx.require("masters.manage")
    ids = set(payload.free_fund_ids)
    known = set((await db.execute(select(FinFund.id).where(FinFund.tenant_id == ctx.tenant_id, FinFund.id.in_(ids or [""])))).scalars().all())
    if ids - known:
        raise bad_request("Choose funds of this city.")
    old = await _setup(db, ctx)
    value = {"freeFundIds": sorted(ids), "safetyLine": float(payload.safety_line) if payload.safety_line is not None else None,
             "payWithinDays": payload.pay_within_days}
    set_setting(db, ctx.tenant_id, "ahead.setup", value, ctx.username, "Money ahead settings changed")
    audit(db, ctx, "AHEAD_SETUP", "SETTING", None, old, value)
    await db.commit()
    return await ahead_setup(ctx, db)
