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
  JOURNAL: 'Journal', RECEIPT: 'Receipt', PAYMENT: 'Payment', CONTRA: 'Cash and bank transfer', OPENING: 'Opening balances',
};

export const HEAD_TYPE: Record<FinHeadType, string> = { INCOME: 'Income', EXPENSE: 'Expenditure', LIABILITY: 'Liability', ASSET: 'Asset' };

export const HEAD_KIND: Record<string, string> = {
  '': 'Ordinary account', CASH: 'Cash in hand', BANK: 'Bank account', CHEQUES: 'Cheques in hand', GATEWAY: 'Online collections awaiting settlement',
  RECEIVABLE: 'Money owed to the city', PAYABLE: 'Money the city owes', DEPOSIT: 'Deposit held', DEPOSIT_CLEARING: 'Deposit billed, not yet held',
  ADVANCE: 'Advance received', SUSPENSE: 'Suspense', MUNICIPAL_FUND: 'Municipal fund',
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

export const MODULE_NAME: Record<string, string> = { PTX: 'Property Tax', WTR: 'Water' };

/** Where a voucher came from, when it was not typed in. */
export const SOURCE_NAME: Record<string, string> = {
  PTX: 'Posted from Property Tax', WTR: 'Posted from Water', BANK: 'Made from an online settlement', DEPOSIT: 'Made from a refundable deposit',
};

export const day = (value: string | null | undefined) => (value ? dateText(value) : '');

/** Who did it, without the mail domain: "accounts.officer". */
export const who = (username: string | null | undefined) => (username || '').split('@')[0];
