"""
Pure accounting rules for Module 4 (no database): what makes a voucher valid, how it is numbered, how it is reversed and how
balances read. Everything money is Decimal, to the paisa.
"""
import calendar
import datetime
from decimal import Decimal
from typing import Dict, List, Sequence, Tuple

from app.core.ptx_calc import money

HEAD_TYPES = ("INCOME", "EXPENSE", "LIABILITY", "ASSET")
# heads that hold money in hand or at the bank: what the cash and bank book shows
CASH_KINDS = ("CASH", "BANK", "CHEQUES", "GATEWAY")
VOUCHER_TYPES = {"JOURNAL": "JV", "RECEIPT": "RV", "PAYMENT": "PV", "CONTRA": "CV", "OPENING": "OB"}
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
