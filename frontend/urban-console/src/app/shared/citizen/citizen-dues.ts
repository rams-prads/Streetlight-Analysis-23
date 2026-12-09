import { PjTone } from '../ui/tag.component';

/** How one bill stands, as a citizen reads it: Paid, Due or Late (spec 7.3). */
export type BillState = 'paid' | 'due' | 'late';

const CENT = 0.005;

/**
 * What is still unpaid on each bill. Payments settle the oldest dues first, so what the account still owes (the ledger is
 * the truth) sits on the newest bills. `newestFirst` must be sorted newest first; the result is in the same order.
 */
export function unpaidByBill(newestFirst: { amount: number }[], owed: number): number[] {
  let left = Math.max(0, owed);
  return newestFirst.map((b) => {
    const unpaid = Math.min(b.amount, left);
    left -= unpaid;
    return unpaid;
  });
}

export function billState(unpaid: number, dueDate: string): BillState {
  if (unpaid <= CENT) return 'paid';
  const [y, m, d] = dueDate.slice(0, 10).split('-').map(Number);
  const now = new Date();
  return new Date(y, m - 1, d) < new Date(now.getFullYear(), now.getMonth(), now.getDate()) ? 'late' : 'due';
}

export const BILL_TONE: Record<BillState, PjTone> = { paid: 'done', due: 'pending', late: 'problem' };

export function billStateText(s: BillState, lang: string): string {
  const te = lang === 'te';
  if (s === 'paid') return te ? 'చెల్లించారు' : 'Paid';
  if (s === 'late') return te ? 'గడువు దాటింది' : 'Late';
  return te ? 'బకాయి' : 'Due';
}

/** "Good morning, Lakshmi", as both portals greet the person who signed in. */
export function greetingText(name: string, lang: string): string {
  const h = new Date().getHours();
  const hello = lang === 'te' ? 'నమస్కారం' : h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
  return name ? `${hello}, ${name}` : hello;
}
