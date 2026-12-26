import { FinBalance, FinHeadType, FinVoucherRow, FinVoucherType } from '../../core/models/fin.model';
import { dateText } from '../../shared/format/pj-format';
import { PjTone } from '../../shared/ui';

export { errorText, saveBlob, todayIso } from '../property-tax/ptx-utils';

const exact = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Money in the books: exact to the paisa with Indian grouping, and blank for nothing, as a ledger column reads. */
export function paise(amount: number | null | undefined): string {
  return amount ? exact.format(amount) : '';
}

/** A balance with its side: "12,500.00 Dr". Nothing held reads "0.00". */
export function balanceText(b: FinBalance | null | undefined): string {
  if (!b) return '';
  return b.amount ? `${exact.format(b.amount)} ${b.side}` : '0.00';
}

export const VOUCHER_TYPE: Record<FinVoucherType, string> = {
  JOURNAL: 'Journal', RECEIPT: 'Receipt', PAYMENT: 'Payment', CONTRA: 'Cash and bank transfer', OPENING: 'Opening balances', CLOSING: 'Year-end close',
};

export const HEAD_TYPE: Record<FinHeadType, string> = { INCOME: 'Income', EXPENSE: 'Expenditure', LIABILITY: 'Liability', ASSET: 'Asset' };

export const HEAD_KIND: Record<string, string> = {
  '': 'Ordinary account', CASH: 'Cash in hand', BANK: 'Bank account', CHEQUES: 'Cheques in hand', GATEWAY: 'Online collections awaiting settlement',
  RECEIVABLE: 'Money owed to the city', PAYABLE: 'Money the city owes', DEPOSIT: 'Deposit held', DEPOSIT_CLEARING: 'Deposit billed, not yet held',
  ADVANCE: 'Advance received', ADVANCE_GIVEN: 'Advance or imprest given', SUSPENSE: 'Suspense', MUNICIPAL_FUND: 'Municipal fund',
};

export function voucherTag(v: Pick<FinVoucherRow, 'status' | 'isReversed' | 'isReversal'>): { tone: PjTone; text: string } {
  if (v.status === 'POSTED') {
    if (v.isReversed) return { tone: 'neutral', text: 'Reversed' };
    return { tone: 'done', text: v.isReversal ? 'Reversal posted' : 'Posted' };
  }
  if (v.status === 'SUBMITTED') return { tone: 'pending', text: 'Waiting for approval' };
  if (v.status === 'REJECTED') return { tone: 'problem', text: 'Sent back' };
  if (v.status === 'DISCARDED') return { tone: 'neutral', text: 'Discarded' };
  return { tone: 'neutral', text: 'Draft' };
}

/** "2026-10" -> "October 2026". */
export function monthName(month: string): string {
  const [y, m] = month.split('-').map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString('en-IN', { month: 'long', year: 'numeric' });
}

export const MODULE_NAME: Record<string, string> = { PTX: 'Property Tax', WTR: 'Water', TRL: 'Trade Licences', UCH: 'User Charges', TPL: 'Town Planning', BPM: 'Building Permissions', FNC: 'Fire NOC' };

/** Where a voucher came from, when it was not typed in. */
export const SOURCE_NAME: Record<string, string> = {
  PTX: 'Posted from Property Tax', WTR: 'Posted from Water', TRL: 'Posted from Trade Licences', UCH: 'Posted from User Charges', TPL: 'Posted from Town Planning', BPM: 'Posted from Building Permissions', FNC: 'Posted from Fire NOC', BANK: 'Made from the bank (settlement or statement line)', ACCRUAL: 'Made as a month-end accrual', CLOSING: 'Made by the year-end close', DEPOSIT: 'Made from a refundable deposit',
  BILL: 'Made from a passed bill', PAYMENT: 'Made from a payment order', ADVANCE: 'Made from advance money returned',
  GRANT: 'Made from the grants register', PAYROLL: 'Made from a payroll run', ASSET: 'Made from the asset register',
  TREASURY: 'Made from loans and investments', STOCK: 'Made from stores movements', GST: 'Made from GST invoices, credit or returns', BOND: 'Made from a municipal bond or its escrow', STAFF: 'Made from a pension or leave valuation',
};

export const day = (value: string | null | undefined) => (value ? dateText(value) : '');

/** Who did it, without the mail domain: "accounts.officer". */
export const who = (username: string | null | undefined) => (username || '').split('@')[0];

export interface FinTag {
  tone: PjTone;
  text: string;
}

const tagFrom = (map: Record<string, FinTag>) => (key: string): FinTag => map[key] || { tone: 'neutral', text: key };

export const vendorTag = tagFrom({
  ACTIVE: { tone: 'done', text: 'Verified' }, PENDING: { tone: 'pending', text: 'To be verified' }, BLOCKED: { tone: 'problem', text: 'Blocked' },
});

export const budgetTag = tagFrom({
  DRAFT: { tone: 'neutral', text: 'Being prepared' }, SUBMITTED: { tone: 'pending', text: 'With the Standing Committee' },
  COMMITTEE: { tone: 'pending', text: 'With the Council' }, APPROVED: { tone: 'done', text: 'In force' }, SUPERSEDED: { tone: 'neutral', text: 'Replaced' },
});

export const moveTag = tagFrom({
  SUBMITTED: { tone: 'pending', text: 'Waiting for approval' }, APPROVED: { tone: 'done', text: 'Approved' }, REJECTED: { tone: 'problem', text: 'Refused' },
});

/** A bill shows where it is in one tag: with the pre-auditor, owed, or paid. */
export function billTag(b: { status: string; paymentStatus: string }): FinTag {
  if (b.status === 'PASSED') {
    if (b.paymentStatus === 'PAID') return { tone: 'done', text: 'Paid' };
    if (b.paymentStatus === 'SETTLED') return { tone: 'done', text: 'Settled' };
    return b.paymentStatus === 'IN_PAYMENT' ? { tone: 'pending', text: 'On a payment order' } : { tone: 'pending', text: 'To be paid' };
  }
  if (b.status === 'SUBMITTED') return { tone: 'pending', text: 'Waiting to be passed' };
  if (b.status === 'RETURNED') return { tone: 'problem', text: 'Sent back' };
  return { tone: 'neutral', text: b.status === 'DRAFT' ? 'Draft' : 'Cancelled' };
}

export const paymentTag = tagFrom({
  PREPARED: { tone: 'pending', text: 'Waiting for approval' }, APPROVED: { tone: 'pending', text: 'With the bank' }, COMPLETED: { tone: 'done', text: 'Completed' },
  REJECTED: { tone: 'problem', text: 'Refused' }, CANCELLED: { tone: 'neutral', text: 'Cancelled' },
});

export const itemTag = tagFrom({
  PENDING: { tone: 'pending', text: 'Waiting' }, PAID: { tone: 'done', text: 'Paid' }, FAILED: { tone: 'problem', text: 'Not paid' },
  DROPPED: { tone: 'neutral', text: 'Dropped' },
});

export const advanceTag = tagFrom({
  REQUESTED: { tone: 'pending', text: 'Waiting for approval' }, REJECTED: { tone: 'problem', text: 'Refused' }, TO_PAY: { tone: 'pending', text: 'To be paid' },
  OUTSTANDING: { tone: 'pending', text: 'Outstanding' }, CLOSED: { tone: 'done', text: 'Closed' },
});

export const COMMITMENT_KIND: Record<string, string> = { WORK_ORDER: 'Work order', PURCHASE_ORDER: 'Purchase order', SANCTION: 'Sanction' };
export const PAY_MODE: Record<string, string> = { E_PAYMENT: 'e-payment', CHEQUE: 'Cheque', TREASURY: 'Treasury' };

/** How a bank match came about. */
export const MATCH_RULE: Record<string, string> = {
  REFERENCE: 'Same reference', AMOUNT_DATE: 'Same amount, near date', MANUAL: 'Matched by hand', EARLIER: 'Cleared before the first statement',
  ENTRY: 'Entered from the statement',
};

export function reconTag(status: string): { tone: PjTone; text: string } {
  if (status === 'APPROVED') return { tone: 'done', text: 'Approved' };
  if (status === 'PREPARED') return { tone: 'pending', text: 'Waiting for approval' };
  return { tone: 'problem', text: 'Sent back' };
}

export function closeTag(status: string | null | undefined): { tone: PjTone; text: string } {
  if (status === 'CLOSED') return { tone: 'done', text: 'Year closed' };
  if (status === 'PREPARED') return { tone: 'pending', text: 'Close waiting for approval' };
  if (status === 'REOPENED') return { tone: 'neutral', text: 'Reopened' };
  if (status === 'REJECTED') return { tone: 'problem', text: 'Close sent back' };
  return { tone: 'neutral', text: 'Not closed' };
}

/** Money with a sign as a bank statement reads: money in is plain, money out has a minus. */
export function signed(amount: number): string {
  return (amount < 0 ? '− ' : '') + exact.format(Math.abs(amount));
}
