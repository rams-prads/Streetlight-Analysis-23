"""
Pure accounting rules for Module 4 (no database): what makes a voucher valid, how it is numbered, how it is reversed and how
balances read. Everything money is Decimal, to the paisa.
"""
import calendar
import random
import re
import datetime
from decimal import Decimal
from typing import Dict, List, Optional, Sequence, Tuple

from app.core.ptx_calc import money

HEAD_TYPES = ("INCOME", "EXPENSE", "LIABILITY", "ASSET")
# heads that hold money in hand or at the bank: what the cash and bank book shows
CASH_KINDS = ("CASH", "BANK", "CHEQUES", "GATEWAY")
VOUCHER_TYPES = {"JOURNAL": "JV", "RECEIPT": "RV", "PAYMENT": "PV", "CONTRA": "CV", "OPENING": "OB", "CLOSING": "YE"}
ZERO = Decimal("0.00")


class VoucherError(ValueError):
    """A voucher that may not be saved; the message is shown to the person preparing it."""


def check_lines(voucher_type: str, lines: Sequence[Dict]) -> Decimal:
    """
    Each line is {"debit", "credit", "kind"} where kind is the account head's kind. Returns the voucher total.
    Rules: at least two lines; each line is a debit or a credit, never both; debits equal credits; a receipt voucher takes
    money in, a payment voucher pays money out, and a contra moves money only between cash and bank.
    """
    if voucher_type not in VOUCHER_TYPES:
        raise VoucherError("Choose the kind of voucher.")
    if len(lines) < 2:
        raise VoucherError("A voucher needs at least two lines: one debit and one credit.")
    debit = credit = ZERO
    for number, line in enumerate(lines, start=1):
        dr, cr = money(line.get("debit") or 0), money(line.get("credit") or 0)
        if dr < 0 or cr < 0:
            raise VoucherError(f"Line {number}: amounts cannot be negative. Put the amount in the other column instead.")
        if (dr == 0) == (cr == 0):
            raise VoucherError(f"Line {number}: enter an amount in Debit or in Credit, not both and not neither.")
        debit, credit = debit + dr, credit + cr
    if debit != credit:
        raise VoucherError(f"Debits (₹{debit}) and credits (₹{credit}) differ by ₹{abs(debit - credit)}. They must be equal.")
    money_in = any(line.get("kind") in CASH_KINDS and money(line.get("debit") or 0) > 0 for line in lines)
    money_out = any(line.get("kind") in CASH_KINDS and money(line.get("credit") or 0) > 0 for line in lines)
    if voucher_type == "RECEIPT" and not money_in:
        raise VoucherError("A receipt voucher needs a debit to a cash or bank account.")
    if voucher_type == "PAYMENT" and not money_out:
        raise VoucherError("A payment voucher needs a credit to a cash or bank account.")
    if voucher_type == "CONTRA" and not all(line.get("kind") in CASH_KINDS for line in lines):
        raise VoucherError("A contra voucher moves money only between cash and bank accounts.")
    return money(debit)


def reversed_lines(lines: Sequence[Dict]) -> List[Dict]:
    """The same lines with debit and credit swapped: posting them cancels the original exactly."""
    return [{**line, "debit": line["credit"], "credit": line["debit"]} for line in lines]


def voucher_number(voucher_type: str, fund_code: str, year_code: str, sequence: int) -> str:
    return f"{VOUCHER_TYPES[voucher_type]}/{fund_code}/{year_code}/{sequence:06d}"


def months_of_year(start_year: int) -> List[Tuple[str, datetime.date, datetime.date]]:
    """The twelve accounting months of the April-to-March year that starts in start_year."""
    out = []
    for offset in range(12):
        month = 4 + offset
        year = start_year + (month - 1) // 12
        month = (month - 1) % 12 + 1
        last = calendar.monthrange(year, month)[1]
        out.append((f"{year}-{month:02d}", datetime.date(year, month, 1), datetime.date(year, month, last)))
    return out


def balance_side(amount: Decimal) -> Dict:
    """A net balance (debits minus credits) as the books print it: an amount and Dr or Cr."""
    amount = money(amount)
    return {"amount": float(abs(amount)), "side": "Cr" if amount < 0 else "Dr"}


# ------------------------------------------------------------------------------------------------
# Phase 2: how a module's subledger entry reads in double entry (FIN-F07)
# ------------------------------------------------------------------------------------------------

# one daily voucher per module and group
GROUPS = {
    "BILLING": ("DEMAND", "DEMAND_REVISION", "INTEREST", "FEE", "PENALTY", "OPENING_ARREAR"),
    "COLLECTION": ("PAYMENT",),
    "CONCESSION": ("REBATE", "OTS_WAIVER", "WAIVER", "WRITE_OFF", "ADJUSTMENT"),
    "REFUND": ("REFUND", "DEPOSIT_HELD"),
    "TRANSFER": ("ROLLOVER", "TRANSFER", "TRANSFER_IN", "TRANSFER_OUT"),
}
GROUP_NAMES = {"BILLING": "bills raised", "COLLECTION": "money collected", "CONCESSION": "rebates, waivers and adjustments",
               "REFUND": "refunds and deposits", "TRANSFER": "amounts moved between balances", "OTHER": "other entries",
               "BANKING": "money banked", "SUSPENSE": "suspense cleared"}


def posting_group(txn_type: str) -> str:
    return next((group for group, types in GROUPS.items() if txn_type in types), "OTHER")


def money_mode(payment_mode: str) -> str:
    """Where collected money sits: cash in the till, cheques in hand, or with the payment gateway until it settles."""
    mode = (payment_mode or "").upper()
    if mode == "CASH":
        return "CASH"
    if mode in ("CHEQUE", "DD"):
        return "CHEQUE"
    return "ONLINE"


def contra_code(txn_type: str, component: str, account_head: str, payment_mode: str, banked: bool = False):
    """
    Every subledger entry changes one balance (what is owed, advance held, deposit held). This names the other side of that
    entry; None for moves between balances, whose entries offset each other. `banked` marks the reversal of money that had
    already reached the bank (a bounced cheque).
    """
    group = posting_group(txn_type)
    if group == "TRANSFER":
        return None
    if txn_type == "OPENING_ARREAR":
        return "OPENING"
    if group == "BILLING":
        return "DEPOSIT_CLEARING" if component == "DEPOSIT" else account_head
    if group == "COLLECTION":
        return "BANKED" if banked else f"MODE:{money_mode(payment_mode)}"
    if txn_type == "REFUND":
        return "REFUNDS_PAYABLE"
    if txn_type == "DEPOSIT_HELD":
        return "DEPOSIT_CLEARING"
    if group == "CONCESSION":
        return account_head
    return f"UNKNOWN:{txn_type}"


def entry_legs(entry: Dict, banked: bool = False) -> List[Tuple[str, Decimal]]:
    """
    [(source code, amount)] for one module entry; a positive amount is a debit. The balance leg is +amount for every bucket:
    more owed is a debit to receivables, and more advance or deposit held (a negative amount) is a credit to that liability.
    """
    amount = money(entry["amount"])
    legs = [(f"BUCKET:{entry['bucket']}", amount)]
    other = contra_code(entry["txn_type"], entry["component"], entry["account_head"], entry.get("payment_mode"), banked)
    if other is not None:
        legs.append((other, -amount))
    return legs


# ------------------------------------------------------------------------------------------------
# Phase 3: payee identifiers, bill deductions and budget availability
# ------------------------------------------------------------------------------------------------

PAN_PATTERN = r"^[A-Z]{3}[ABCFGHLJPT][A-Z][0-9]{4}[A-Z]$"
GSTIN_PATTERN = r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$"
_BASE36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_check_digit(first14: str) -> str:
    total = 0
    for index, char in enumerate(first14):
        product = _BASE36.index(char) * (1 if index % 2 == 0 else 2)
        total += product // 36 + product % 36
    return _BASE36[(36 - total % 36) % 36]


def gstin_problem(gstin: str, pan: str = None) -> str:
    """Why a GSTIN cannot be right, or an empty string. This checks its shape; it does not ask the GST network."""
    if not re.match(GSTIN_PATTERN, gstin):
        return "That is not the shape of a GSTIN (15 characters, for example 36ABCDE1234F1Z5)."
    if gstin_check_digit(gstin[:14]) != gstin[14]:
        return "The last character of the GSTIN does not match the rest. Check it against the certificate."
    if pan and gstin[2:12] != pan:
        return "The GSTIN belongs to a different PAN."
    return ""


def deduction_amount(rate, base, qualifying, threshold) -> Decimal:
    """`rate` percent of `base`, when the qualifying value (the contract, or the bill itself) is above the threshold."""
    if money(qualifying) <= money(threshold or 0):
        return ZERO
    return money(money(base) * Decimal(str(rate)) / Decimal("100"))


def budget_available(budget, moved, actual, committed, pending) -> Decimal:
    """What is still free on a budget line: the estimate and what was moved in or out, less spent, set aside and waiting."""
    return money(money(budget) + money(moved) - money(actual) - money(committed) - money(pending))


# ------------------------------------------------------------------------------------------------
# Phase 4: bank statements and reconciliation (FIN-F22)
# ------------------------------------------------------------------------------------------------

_DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d %b %Y")


def bank_date(text: str) -> datetime.date:
    """A date as banks write it: 2026-11-30, 30-11-2026, 30/11/2026 or 30 Nov 2026. Day comes before month."""
    for pattern in _DATE_FORMATS:
        try:
            return datetime.datetime.strptime(text.strip(), pattern).date()
        except ValueError:
            continue
    raise ValueError(f"'{text}' is not a date this can read.")


def plain_reference(text: str) -> str:
    """A reference compared without spaces, slashes or case; too short to identify anything is treated as none."""
    value = re.sub(r"[^A-Z0-9]", "", (text or "").upper())
    return value if len(value) >= 5 else ""


def auto_match(statement: Sequence[Dict], books: Sequence[Dict], days: int) -> List[Tuple[List[str], List[str], str]]:
    """
    Pairs unmatched statement lines with unmatched bank-account entries. Each item is {"id", "date", "amount", "reference"} and
    statement lines also carry "description"; money into the account is positive on both sides. Returns
    [(statement ids, entry ids, rule)]. Only certain matches are made: the same reference adding to the same amount, or one
    amount within `days` that has exactly one partner on each side. Everything else waits for a person.
    """
    groups: List[Tuple[List[str], List[str], str]] = []
    used_s, used_b = set(), set()

    def take(s_ids, b_ids, rule):
        groups.append((list(s_ids), list(b_ids), rule))
        used_s.update(s_ids)
        used_b.update(b_ids)

    by_reference: Dict[str, List[Dict]] = {}
    for entry in books:
        ref = plain_reference(entry.get("reference"))
        if ref:
            by_reference.setdefault(ref, []).append(entry)
    for ref, entries in by_reference.items():
        lines = [x for x in statement if x["id"] not in used_s
                 and (plain_reference(x.get("reference")) == ref or ref in re.sub(r"[^A-Z0-9]", "", (x.get("description") or "").upper()))]
        entries = [e for e in entries if e["id"] not in used_b]
        if lines and entries and money(sum((money(x["amount"]) for x in lines), ZERO)) == money(sum((money(e["amount"]) for e in entries), ZERO)):
            take([x["id"] for x in lines], [e["id"] for e in entries], "REFERENCE")

    def near(a, b) -> bool:
        return money(a["amount"]) == money(b["amount"]) and abs((a["date"] - b["date"]).days) <= days

    found = True
    while found:  # a match made can leave another line with only one partner
        found = False
        for line in statement:
            if line["id"] in used_s:
                continue
            candidates = [e for e in books if e["id"] not in used_b and near(line, e)]
            if len(candidates) != 1:
                continue
            others = [x for x in statement if x["id"] not in used_s and near(x, candidates[0])]
            if len(others) == 1:
                take([line["id"]], [candidates[0]["id"]], "AMOUNT_DATE")
                found = True
    return groups


def reconciliation(statement_balance, book_balance, unmatched_statement: Sequence, unmatched_books: Sequence) -> Dict[str, Decimal]:
    """
    From the balance in the books to the balance on the statement. `unmatched_*` are signed amounts (money in is positive):
    entries the bank has not shown yet, and bank lines the books do not have yet. `unexplained` must be zero.
    """
    not_credited = sum((money(a) for a in unmatched_books if money(a) > 0), ZERO)
    not_presented = -sum((money(a) for a in unmatched_books if money(a) < 0), ZERO)
    bank_in = sum((money(a) for a in unmatched_statement if money(a) > 0), ZERO)
    bank_out = -sum((money(a) for a in unmatched_statement if money(a) < 0), ZERO)
    expected = money(money(book_balance) - not_credited + not_presented + bank_in - bank_out)
    return {"depositsNotCredited": money(not_credited), "paymentsNotPresented": money(not_presented), "bankCreditsNotBooked": money(bank_in),
            "bankDebitsNotBooked": money(bank_out), "expected": expected, "unexplained": money(money(statement_balance) - expected)}


# ------------------------------------------------------------------------------------------------
# Phase 5: depreciation, loan schedules, stock and GST
# ------------------------------------------------------------------------------------------------

def monthly_depreciation(cost, salvage_percent, life_years: int, so_far, months: int) -> Decimal:
    """Straight line: the cost less what is kept at the end, spread over the life; never below what is kept."""
    if life_years <= 0 or months <= 0:
        return ZERO
    depreciable = money(money(cost) * (Decimal("100") - Decimal(str(salvage_percent))) / Decimal("100"))
    each = money(depreciable / Decimal(life_years * 12) * months)
    return max(min(each, depreciable - money(so_far)), ZERO)


def add_months(day: datetime.date, months: int) -> datetime.date:
    index = day.year * 12 + day.month - 1 + months
    year, month = index // 12, index % 12 + 1
    return datetime.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def loan_schedule(principal, rate, drawn_on: datetime.date, instalments: int, every_months: int, first_due: datetime.date) -> List[Dict]:
    """Equal repayments of principal; interest on what was outstanding, by days, at a yearly rate on a 365-day year."""
    principal = money(principal)
    each = money(principal / instalments)
    left, since, out = principal, drawn_on, []
    for number in range(1, instalments + 1):
        due = add_months(first_due, (number - 1) * every_months)
        repay = left if number == instalments else min(each, left)
        interest = money(left * Decimal(str(rate)) / Decimal("100") * (due - since).days / Decimal("365"))
        out.append({"number": number, "due_on": due, "principal": repay, "interest": interest})
        left, since = left - repay, due
    return out


def interest_between(outstanding, rate, since: datetime.date, upto: datetime.date) -> Decimal:
    return money(money(outstanding) * Decimal(str(rate)) / Decimal("100") * max((upto - since).days, 0) / Decimal("365"))


def average_issue(on_hand, held_value, quantity) -> Decimal:
    """What `quantity` leaving stock is worth at the weighted average; taking everything takes the whole value."""
    on_hand, quantity = Decimal(str(on_hand)), Decimal(str(quantity))
    if on_hand <= 0:
        return ZERO
    if quantity >= on_hand:
        return money(held_value)
    return money(money(held_value) * quantity / on_hand)


def gst_split(taxable, rate, interstate: bool) -> Dict[str, Decimal]:
    """Tax on a supply: integrated tax between states, otherwise halved between the centre and the state."""
    tax = money(money(taxable) * Decimal(str(rate)) / Decimal("100"))
    if interstate:
        return {"cgst": ZERO, "sgst": ZERO, "igst": tax}
    half = money(tax / 2)
    return {"cgst": half, "sgst": tax - half, "igst": ZERO}


def set_off(output: Dict[str, Decimal], credit: Dict[str, Decimal]) -> Dict[str, Dict[str, Decimal]]:
    """
    Input credit against tax due, in the order the law allows: integrated credit first (against integrated, then central, then
    state tax), then central credit against central and integrated, then state credit against state and integrated. Central and
    state credit never meet. Returns used[credit][tax] and the tax left to pay.
    """
    due = {k: money(output.get(k, 0)) for k in ("IGST", "CGST", "SGST")}
    have = {k: money(credit.get(k, 0)) for k in ("IGST", "CGST", "SGST")}
    used: Dict[str, Dict[str, Decimal]] = {}
    for source, targets in (("IGST", ("IGST", "CGST", "SGST")), ("CGST", ("CGST", "IGST")), ("SGST", ("SGST", "IGST"))):
        for target in targets:
            amount = min(have[source], due[target])
            if amount > 0:
                used.setdefault(source, {})[target] = amount
                have[source] -= amount
                due[target] -= amount
    return {"used": used, "payable": due, "carried": have}


# ------------------------------------------------------------------------------------------------
# Phase 6: the health index, audit sampling, bond schedules and the escrow
# ------------------------------------------------------------------------------------------------

def indicator_score(value: Optional[float], floor: float, target: float) -> Optional[int]:
    """0 at the floor or worse, 100 at the target or better, in a straight line between. A target below the floor means lower is better."""
    if value is None or floor == target:
        return None
    share = (float(value) - float(floor)) / (float(target) - float(floor))
    return round(max(0.0, min(1.0, share)) * 100)


def health_index(indicators: List[Dict]) -> Optional[int]:
    """The weighted average of the indicators that have a score; those without data are left out, not counted as nothing."""
    known = [x for x in indicators if x.get("score") is not None and x.get("weight", 0) > 0]
    weight = sum(x["weight"] for x in known)
    return round(sum(x["score"] * x["weight"] for x in known) / weight) if weight else None


def health_band(score: Optional[int]) -> str:
    if score is None:
        return "UNKNOWN"
    return "GOOD" if score >= 70 else "WATCH" if score >= 40 else "WEAK"


def draw_sample(population: List[Dict], above, random_count: int, seed: str) -> List[Dict]:
    """Every entry at or above the amount, then a draw from the rest that the same seed repeats. Rows need `id` and `amount`."""
    above = money(above)
    rows = sorted(population, key=lambda x: x["id"])
    large = [x for x in rows if above > 0 and money(x["amount"]) >= above]
    rest = [x for x in rows if x not in large]
    drawn = random.Random(seed).sample(rest, min(random_count, len(rest)))
    return [{**x, "why": "VALUE"} for x in large] + [{**x, "why": "DRAWN"} for x in drawn]


def bond_schedule(amount, rate, issued_on: datetime.date, tenor_years: int, coupon_months: int, redemption_instalments: int) -> List[Dict]:
    """
    Interest every coupon period on what is outstanding, by days on a 365-day year. The principal comes back in equal parts on
    the last `redemption_instalments` coupon dates.
    """
    periods = tenor_years * 12 // coupon_months
    parts = max(1, min(redemption_instalments, periods))
    amount = money(amount)
    each = money(amount / parts)
    left, since, out = amount, issued_on, []
    for number in range(1, periods + 1):
        due = add_months(issued_on, number * coupon_months)
        principal = ZERO
        if number > periods - parts:
            principal = left if number == periods else min(each, left)
        interest = money(left * Decimal(str(rate)) / Decimal("100") * (due - since).days / Decimal("365"))
        out.append({"number": number, "due_on": due, "principal": principal, "interest": interest})
        left, since = left - principal, due
    return out


def accrued_share(amount, since: datetime.date, due: datetime.date, on: datetime.date) -> Decimal:
    """How much of a payment due on `due` should be put by on `on`, building up evenly from `since`."""
    if on >= due:
        return money(amount)
    return money(money(amount) * max((on - since).days, 0) / Decimal(max((due - since).days, 1)))


def waterfall(available, needs: List) -> Dict:
    """Fills each (name, need) in turn from what is available. Returns what each got, what is left over and what is short."""
    left, got, short = money(available), {}, ZERO
    for name, need in needs:
        need = max(money(need), ZERO)
        got[name] = min(need, max(left, ZERO))
        left -= got[name]
        short += need - got[name]
    return {"given": got, "released": max(left, ZERO), "shortfall": short}
