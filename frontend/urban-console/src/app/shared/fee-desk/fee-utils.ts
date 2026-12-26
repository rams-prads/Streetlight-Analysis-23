import { dateText, moneyExact, plural } from '../format/pj-format';
import { Ask, RegisterSpec, fact } from '../register';
import { PjTone } from '../ui';

/** The counter every fee-taking module shares: what is owed, receipts, the cashier's day and money given back. */

export interface FeePart { en: string; amount: number }
export interface FeeDue { refNo: string; title: string; name: string; mobile: string | null; wardNo: number | null; due: number; parts: FeePart[] }
export interface FeeReceipt {
  receiptNo: string; refNo: string; amount: number; mode: string; channel: string; reference: string | null; payerName: string | null; status: string; code: string; collectedBy: string; date: string; at: string;
  closed: boolean; bankedOn: string | null; parts: FeePart[]; title?: string; name?: string;
}
export interface FeeRefund {
  refundNo: string; refNo: string; amount: number; reason: string; state: string; askedBy: string; askedAt: string; decidedBy: string | null; decidedAt: string | null; note: string | null; parts: FeePart[]; canDecide?: boolean;
}
export interface FeeMoney { receipts: FeeReceipt[]; refunds: FeeRefund[] }
export interface FeeDesk {
  received: number; receipts: number; modes: { mode: string; count: number; amount: number }[]; last: FeeReceipt[]; openDays: { date: string; receipts: number; cash: number; other: number }[]; cashier: boolean; canCheck: boolean;
  canApprove: boolean;
}
export interface FeeClose {
  id: string; collector: string; date: string; receipts: number; cash: number; other: number; declared: number; received: number | null; difference: number; status: string; checkedBy: string | null; remark: string | null;
  banked?: string | null;
}

const MODE: Record<string, string> = { CASH: 'Cash', UPI: 'UPI', CARD: 'Card', ONLINE: 'Online' };
export const modeText = (m: string): string => MODE[m] || m;

const REFUND: Record<string, [string, PjTone]> = { ASKED: ['For the Commissioner', 'pending'], APPROVED: ['With Finance to pay', 'done'], REFUSED: ['Not given back', 'neutral'], DROPPED: ['Not needed any more', 'neutral'] };
export const refundTag = (state: string): { text: string; tone: PjTone } => ({ text: REFUND[state]?.[0] || state, tone: REFUND[state]?.[1] || 'neutral' });

const enc = encodeURIComponent;
const partsText = (p: FeePart[]): string => p.map((x) => `${x.en} ${moneyExact(x.amount)}`).join(', ');

/** Taking one payment. What is owed is always paid in full, so the amount is shown, not asked. */
export function payAsk(d: FeeDue, key: string): Ask {
  return {
    heading: `Take a payment from ${d.name}`, intro: `${d.title}, ${d.refNo}: ${moneyExact(d.due)} to pay.`, path: '/money/payments', saveText: `Take ${moneyExact(d.due)}`,
    fields: [
      { key: 'mode', label: 'Way of paying', kind: 'choice', value: 'CASH', options: ['CASH', 'UPI', 'CARD'].map((m) => ({ value: m, text: modeText(m) })) },
      { key: 'reference', label: 'Reference number', kind: 'text', min: 4, hint: 'From the person’s phone or the card machine', when: (v) => v['mode'] !== 'CASH' },
      { key: 'payerName', label: 'Paid by', kind: 'text', optional: true, hint: 'If somebody else pays' },
    ],
    body: (v) => ({ ...v, payerName: v['payerName'] || null, reference: v['reference'] || null, refNo: d.refNo, amount: d.due, idempotencyKey: key }),
  };
}

export function closeAsk(d: { date: string; receipts: number; cash: number; other: number }): Ask {
  return {
    heading: `Close ${dateText(d.date)}`, saveText: 'Close the day', path: '/money/day-closes',
    intro: `${plural(d.receipts, 'receipt')}: ${moneyExact(d.cash)} in cash and ${moneyExact(d.other)} by UPI and card. Count the cash before you write it down. No more receipts can be given for a closed day.`,
    fields: [
      { key: 'declaredCash', label: 'Cash counted (Rs)', kind: 'money', min: 0 },
      { key: 'remark', label: 'Why the count is different', kind: 'long', when: (v) => v['declaredCash'] !== '' && Number(v['declaredCash']) !== Number(d.cash) },
    ],
    body: (v) => ({ ...v, closeDate: d.date }), done: () => `${dateText(d.date)} is closed. The office checks the cash next.`,
  };
}

function checkAsk(d: FeeClose): Ask {
  return {
    heading: `Check the cash of ${d.collector}`, saveText: 'Cash received', path: `/money/day-closes/${enc(d.id)}/check`,
    intro: `${dateText(d.date)}: the receipts say ${moneyExact(d.cash)} in cash, and ${moneyExact(d.declared)} was counted.`,
    fields: [
      { key: 'receivedCash', label: 'Cash handed over (Rs)', kind: 'money', min: 0, value: String(d.declared) },
      { key: 'remark', label: 'Why the money is different', kind: 'long', when: (v) => v['receivedCash'] !== '' && Number(v['receivedCash']) !== Number(d.cash) },
    ],
    done: () => `The cash of ${dateText(d.date)} is received.`,
  };
}

function decideAsk(r: FeeRefund, yes: boolean): Ask {
  return {
    heading: yes ? `Give back ${moneyExact(r.amount)}` : `Do not give back ${moneyExact(r.amount)}`, saveText: yes ? 'Approve the refund' : 'Refuse the refund', danger: !yes, path: `/money/refunds/${enc(r.refundNo)}/decide`,
    intro: yes ? `${r.reason}. Finance pays the applicant once you approve.` : `${r.reason}. The applicant sees what you write.`,
    fields: [{ key: 'note', label: yes ? 'Note for the file' : 'Why it is not given back', kind: 'long', min: 3 }], body: (v) => ({ ...v, approve: yes }),
    done: () => (yes ? `${moneyExact(r.amount)} is with Finance to be paid.` : 'The refund was refused.'),
  };
}

/** The receipts given: one's own for a cashier, all of them for the office. */
export function receiptsSpec(print: (r: FeeReceipt) => void): RegisterSpec<FeeReceipt> {
  return {
    path: '/money/receipts', label: 'Receipts', one: 'receipt', many: 'receipts', placeholder: 'Receipt or application number, or who paid', icon: 'ri-receipt-line', emptyHeading: 'No receipts yet',
    emptyText: 'Every payment, at the counter or online, gives a receipt that shows here.', id: (r) => r.receiptNo, title: (r) => r.receiptNo,
    tag: (r) => (r.bankedOn ? { text: 'In the bank', tone: 'done' } : r.closed || r.channel === 'PORTAL' ? { text: 'With the office', tone: 'info' } : { text: 'With the cashier', tone: 'pending' }), stateHead: 'Money',
    columns: [
      { head: 'Receipt', text: (r) => r.receiptNo, note: (r) => dateText(r.date), noteHead: 'Date' },
      { head: 'Application', text: (r) => r.refNo, note: (r) => r.payerName || '', noteHead: 'Paid by' },
      { head: 'Way', text: (r) => modeText(r.mode), from: 'md' },
      { head: 'Amount', text: (r) => moneyExact(r.amount), num: true },
    ],
    facts: (r) => [...fact('Date', dateText(r.date)), ...fact('Application', r.refNo), ...fact('Paid by', r.payerName), ...fact('Way of paying', modeText(r.mode)), ...fact('Reference', r.reference), ...fact('For', partsText(r.parts)), ...fact('Amount', moneyExact(r.amount)),
      ...fact('Taken by', r.channel === 'PORTAL' ? 'Paid online' : r.collectedBy)],
    actions: (r) => [{ text: 'See and print it', run: print }], exports: true,
  };
}

/** Closed days: the cashier follows them, the office receives the cash. */
export function closesSpec(canCheck: boolean): RegisterSpec<FeeClose> {
  return {
    path: '/money/day-closes', label: 'Closed days', one: 'closed day', many: 'closed days', placeholder: 'Name of the cashier', icon: 'ri-safe-2-line', emptyHeading: 'No closed days', emptyText: 'A day shows here once the cashier closes it.',
    id: (d) => d.id, title: (d) => `${dateText(d.date)}, ${d.collector}`, tag: (d) => (d.status === 'VERIFIED' ? { text: 'Cash received', tone: 'done' } : { text: 'To check', tone: 'pending' }), groupKey: 'status',
    groups: [{ value: '', text: 'All' }, { value: 'SUBMITTED', text: 'To check' }, { value: 'VERIFIED', text: 'Cash received' }],
    columns: [
      { head: 'Day', text: (d) => dateText(d.date), note: (d) => d.collector, noteHead: 'Cashier' }, { head: 'Receipts', text: (d) => String(d.receipts), num: true, from: 'md' }, { head: 'Cash', text: (d) => moneyExact(d.cash), num: true },
      { head: 'UPI and card', text: (d) => moneyExact(d.other), num: true, from: 'md' }, { head: 'Difference', text: (d) => (Number(d.difference) ? moneyExact(d.difference) : 'None'), num: true },
    ],
    facts: (d) => [...fact('Cashier', d.collector), ...fact('Receipts', String(d.receipts)), ...fact('Cash on the receipts', moneyExact(d.cash)), ...fact('Cash counted', moneyExact(d.declared)), ...fact('Cash received', d.received == null ? '' : moneyExact(d.received)),
      ...fact('UPI and card', moneyExact(d.other)), ...fact('Checked by', d.checkedBy), ...fact('Remark', d.remark)],
    actions: (d) => (canCheck && d.status === 'SUBMITTED' ? [{ text: 'Check the cash', ask: checkAsk }] : []), exports: true,
  };
}

export function refundsSpec(): RegisterSpec<FeeRefund> {
  return {
    path: '/money/refunds', label: 'Refunds', one: 'refund', many: 'refunds', placeholder: 'Refund or application number', icon: 'ri-refund-2-line', emptyHeading: 'No refunds', emptyText: 'When an application is refused, the part of the fee the city returns shows here.',
    id: (r) => r.refundNo, title: (r) => r.refundNo, tag: (r) => refundTag(r.state),
    groups: [{ value: 'ASKED', text: 'To decide' }, { value: 'APPROVED', text: 'Approved' }, { value: '', text: 'All' }],
    columns: [
      { head: 'Refund', text: (r) => r.refundNo, note: (r) => dateText(r.askedAt), noteHead: 'Asked on' }, { head: 'Application', text: (r) => r.refNo }, { head: 'Reason', text: (r) => r.reason, from: 'md' }, { head: 'Amount', text: (r) => moneyExact(r.amount), num: true },
    ],
    facts: (r) => [...fact('Application', r.refNo), ...fact('Amount', moneyExact(r.amount)), ...fact('Made up of', partsText(r.parts)), ...fact('Reason', r.reason), ...fact('Asked by', `${r.askedBy}, ${dateText(r.askedAt)}`),
      ...fact('Decided by', r.decidedBy ? `${r.decidedBy}, ${dateText(r.decidedAt)}` : ''), ...fact('Note', r.note)],
    actions: (r) => (r.canDecide ? [{ text: 'Approve the refund', ask: (x) => decideAsk(x, true) }, { text: 'Refuse', danger: true, ask: (x) => decideAsk(x, false) }] : []), exports: true,
  };
}
