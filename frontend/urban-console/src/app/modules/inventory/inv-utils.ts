import { InvItem, InvOptions, InvRequestRow, InvStanding } from '../../core/models/inv.model';
import { PjTone } from '../../shared/ui';
import { num } from '../user-charges/uch-utils';

import { rupees } from '../user-charges/uch-utils';
export { dayFrom, num, rupees, rupeesShort } from '../user-charges/uch-utils';

export function can(o: InvOptions | null | undefined, ...keys: string[]): boolean {
  return !!o && keys.some((k) => o.can.includes(k));
}

/** A quantity as people write it: up to three places, none that say nothing. */
export function count(v: number | string | null | undefined): string {
  return new Intl.NumberFormat('en-IN', { maximumFractionDigits: 3 }).format(num(v) || 0);
}

const SHORT_UNITS = ['nos', 'ltr', 'mtr', 'sqm', 'cum', 'rmt', 'qtl', 'doz', 'each'];

/** bags, boxes, m, no.: a unit that is a word takes its plural, a short form stays (as unit_word in inv_calc.py). */
export function unitWord(unit: string, v: number | string | null | undefined): string {
  const word = unit.split(' ').pop() || '', n = Math.abs(num(v) || 0);
  if (!/^[a-z]{3,}$/i.test(word) || SHORT_UNITS.includes(word.toLowerCase()) || word.endsWith('s') || (n > 0 && n <= 1)) return unit;
  return /(x|ch|sh)$/.test(word) ? `${unit}es` : `${unit}s`;
}

/** "12 m", "380 bags": the quantity with its unit, never parted at a line's end. */
export function qty(v: number | string | null | undefined, unit?: string | null): string {
  return unit ? `${count(v)}\u00a0${unitWord(unit, v)}` : count(v);
}

/** Two quantities added or taken away, without the dust binary fractions leave. */
export const sum = (...v: number[]): number => Math.round(v.reduce((a, b) => a + b, 0) * 1000) / 1000;

export const NEED_TEXT: Record<string, string> = { V: 'Vital', E: 'Essential', D: 'Can wait' };
export const NEED_HELP: Record<string, string> = { V: 'Work stops without it', E: 'Work slows without it', D: 'Work goes on without it for a while' };

export const STANDING: Record<InvStanding, { tone: PjTone; text: string }> = {
  OUT: { tone: 'problem', text: 'None left' },
  LOW: { tone: 'problem', text: 'Below the least' },
  REORDER: { tone: 'pending', text: 'Time to order' },
  OK: { tone: 'done', text: 'Enough' },
  OVER: { tone: 'info', text: 'More than needed' },
};

/** How long it lasts at the rate it is used, as a person would say it. */
export function lastsText(x: Pick<InvItem, 'lastsDays' | 'free'>): string {
  if (x.lastsDays == null) return x.free > 0 ? 'Not used lately' : '';
  if (x.lastsDays <= 0) return '';
  if (x.lastsDays > 730) return 'Lasts over two years';
  return x.lastsDays > 90 ? `Lasts about ${Math.round(x.lastsDays / 30)} months` : `Lasts about ${x.lastsDays} ${x.lastsDays === 1 ? 'day' : 'days'}`;
}

const REQUEST_TONE: Record<string, PjTone> = { ASKED: 'pending', WAITING: 'pending', PART: 'info', READY: 'info', GIVEN: 'done', REFUSED: 'problem', CANCELLED: 'neutral' };

/** A request's tag: late first, then what it waits for. */
export function requestTag(x: Pick<InvRequestRow, 'state' | 'stateText' | 'late'>): { tone: PjTone; text: string } {
  return x.late ? { tone: 'problem', text: `${x.stateText}, late` } : { tone: REQUEST_TONE[x.state] || 'neutral', text: x.stateText };
}

/** The last day of a lot: how near it is, and how it should look. */
export function expiryText(daysLeft: number | null): { text: string; tone: PjTone } | null {
  if (daysLeft == null) return null;
  if (daysLeft < 0) return { text: 'Past its last day', tone: 'problem' };
  if (daysLeft === 0) return { text: 'Last day today', tone: 'problem' };
  return { text: `${daysLeft} ${daysLeft === 1 ? 'day' : 'days'} left`, tone: daysLeft <= 60 ? 'pending' : 'neutral' };
}

export function awayText(m: number | null | undefined): string {
  return m == null ? '' : m < 1000 ? `${Math.round(m / 10) * 10} m away` : `${(m / 1000).toFixed(1)} km away`;
}

/** The web address a label holds: the phone's own camera opens it. */
export const labelUrl = (path: string, origin = window.location.origin): string => `${origin}/s/${path}`;

/** An estimate is not known to the paisa, nor a monthly use to the gram. */
export const roughly = (v: number | string | null | undefined): string => rupees(v == null ? v : Math.round(Number(v)));
export const aboutQty = (v: number, unit: string): string => qty(Number(v) >= 10 ? Math.round(Number(v)) : Math.round(Number(v) * 10) / 10, unit);
