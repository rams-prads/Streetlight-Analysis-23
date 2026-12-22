import { GrvDriver, GrvIndexPart, GrvIndexRow, GrvIndicator } from '../../core/models/grv.model';
import { channelText, plural } from './grv-utils';
import { SERVICES } from './knowledge-utils';

export const TOUCHES: Record<string, string> = { COMPLAINT: 'Complaints', APPLICATION: 'Applications', PAYMENT: 'Payments', COUNTER: 'Counter visits' };
export const TOUCH_ONE: Record<string, string> = { COMPLAINT: 'Complaint', APPLICATION: 'Application', PAYMENT: 'Payment', COUNTER: 'Counter visit' };
export const PARTS: { key: GrvIndexPart; label: string; what: string }[] = [
  { key: 'transaction', label: 'How dealings felt', what: 'Happy answers against unhappy ones, after complaints, applications, payments and counter visits' },
  { key: 'quality', label: 'How well things were fixed', what: 'Confirmed by the citizen, not opened again, in time, and passed in random checks' },
  { key: 'perception', label: 'What people say of their ward', what: 'Ward surveys. Social media is not connected yet' },
];

/** This month and the ones before it, as the server names them: 2026-12. */
export function monthChoices(count = 13, now = new Date()): { code: string; label: string }[] {
  return Array.from({ length: count }, (_, i) => {
    const d = new Date(now.getFullYear(), now.getMonth() - i, 1);
    return { code: `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`, label: d.toLocaleDateString('en-GB', { month: 'long', year: 'numeric' }) };
  });
}

const num = (v: number) => (Number.isInteger(v) ? v.toLocaleString('en-IN') : v.toFixed(1));

export function valueText(i: Pick<GrvIndicator, 'value' | 'unit' | 'state'>): string {
  if (i.state === 'NOT_CONNECTED') return 'Not connected';
  if (i.value === null) return 'Nothing yet';
  return i.unit === '%' ? `${num(i.value)}%` : i.unit === 'days' ? `${num(i.value)} ${i.value === 1 ? 'day' : 'days'}` : num(i.value);
}

/** How an indicator moved, in words, and whether that is good. A change too small to matter says so. */
export function changeText(i: Pick<GrvIndicator, 'change' | 'unit' | 'better'>): { text: string; tone: 'good' | 'bad' | 'same' } | null {
  if (i.change === null || i.change === undefined) return null;
  if (Math.abs(i.change) < 0.05) return { text: 'No change', tone: 'same' };
  const up = i.change > 0;
  return { text: `${up ? 'Up' : 'Down'} ${num(Math.abs(i.change))}${i.unit === '%' ? ' points' : i.unit === 'days' ? ' days' : ''}`, tone: up === (i.better === 'up') ? 'good' : 'bad' };
}

/** The best few and the ones that need help, never the same place in both. */
export function ends(rows: GrvIndexRow[], count = 5): { best: GrvIndexRow[]; worst: GrvIndexRow[] } {
  if (rows.length <= count) return { best: rows, worst: [] };
  const best = rows.slice(0, count);
  return { best, worst: rows.slice(count).slice(-count).reverse() };
}

/** A service by the short name people use for it. */
export function serviceName(code: string, name: string): string {
  return SERVICES.find((s) => s.code === code)?.text || name;
}

/** A row of a league table, with services and channels named as the rest of the module names them. */
export function rowName(by: string, key: string, name: string): string {
  return by === 'channel' ? channelText(key) : by === 'service' ? serviceName(key, name) : name;
}

/** What people were unhappy about: a kind of complaint, or a service and where they met it. */
export function driverName(d: GrvDriver): string {
  return d.touch === 'COMPLAINT' ? d.name : `${serviceName(d.key, d.name)}: ${TOUCHES[d.touch].toLowerCase()}`;
}

/** Why people were unhappy about something. */
export function driverText(d: GrvDriver): string {
  const why = [d.late && `${d.late} fixed late`, d.reopened && `${d.reopened} opened again`].filter(Boolean).join(', ');
  return `${plural(d.unhappy, 'unhappy answer')}${why ? `: ${why}` : ''}`;
}
