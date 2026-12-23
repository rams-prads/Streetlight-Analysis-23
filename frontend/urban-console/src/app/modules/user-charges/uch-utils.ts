import { UchChoice, UchMoney, UchOptions } from '../../core/models/uch.model';
import { dateText, moneyExact, moneyShort, moneyWhole, monthText } from '../../shared/format/pj-format';
import { AskOption, AskPreview } from '../../shared/register';
import { PjTone } from '../../shared/ui';

/** Money from this module comes as text; nothing comes as nothing. */
export const num = (v: UchMoney | null | undefined): number | null => (v === null || v === undefined || v === '' ? null : Number(v));
export const rupees = (v: UchMoney | null | undefined): string => (num(v) === null ? '–' : num(v)! % 1 ? moneyExact(num(v)) : moneyWhole(num(v)));
export const rupeesShort = (v: UchMoney | null | undefined): string => moneyShort(num(v));
/** A sum left out when there is none. */
export const ifAny = (v: UchMoney | null | undefined): string => (num(v) ? rupees(v) : '');

export function can(o: UchOptions | null | undefined, ...keys: string[]): boolean {
  return !!o && keys.some((k) => o.can.includes(k));
}

export function optionsOf(list: UchChoice[] | undefined, te = false): AskOption[] {
  return (list || []).map((x) => ({ value: x.code, text: (te && x.nameTe) || x.name }));
}

/** What an account can be billed as. Vendors come from Trade Licences and are never chosen here. */
export function billedAs(o: UchOptions): AskOption[] {
  return optionsOf(o.categories.filter((c) => c.grp !== 'VENDOR'));
}

export function wardOptions(o: UchOptions, te = false): AskOption[] {
  return o.wards.map((w) => ({ value: w.id, text: `${te ? 'వార్డు' : 'Ward'} ${w.number}, ${w.name}` }));
}

/** For a list's filter. */
export function wardFilter(o: UchOptions) {
  return { key: 'ward', label: 'Ward', options: o.wards.map((w) => ({ value: w.id, text: `Ward ${w.number}, ${w.name}` })) };
}

export function departments(o: UchOptions): UchChoice[] {
  return Array.isArray(o.departments) ? o.departments : Object.entries(o.departments || {}).map(([code, name]) => ({ code, name }));
}

/** The parts of a time on the city's own clock ("2026-12-24T17:00:00"): read as written, never moved to another time zone. */
function parts(v: string | null | undefined): { day: string; hour: number; minute: number } | null {
  const m = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})/.exec(v || '');
  return m ? { day: m[1], hour: Number(m[2]), minute: Number(m[3]) } : null;
}

export function clockText(hour: number, minute: number): string {
  return `${hour % 12 || 12}${minute ? `:${String(minute).padStart(2, '0')}` : ''} ${hour < 12 ? 'am' : 'pm'}`;
}

/** "24 Dec 2026, 5 pm" for a time on the city's clock. */
export function cityWhen(v: string | null | undefined, lang: 'en' | 'te' = 'en'): string {
  const p = parts(v);
  return p ? `${dateText(p.day, lang)}, ${clockText(p.hour, p.minute)}` : '';
}

/** "24 Dec 2026, 5 pm to 9 pm": from when to when, with the day said once when both are on it. */
export function citySpan(from: string, to: string, lang: 'en' | 'te' = 'en'): string {
  const end = parts(to), until = end && cityDay(from) === cityDay(to) ? clockText(end.hour, end.minute) : cityWhen(to, lang);
  return `${cityWhen(from, lang)} ${lang === 'te' ? 'నుండి' : 'to'} ${until}`;
}

/** "08:00" as "8 am". */
export function openText(from: string, to: string, te = false): string {
  const t = (v: string) => clockText(Number(v.slice(0, 2)), Number(v.slice(3, 5)));
  return from === '00:00' && ['23:59', '24:00'].includes(to) ? (te ? 'పగలు, రాత్రి' : 'Day and night') : te ? `${t(from)} – ${t(to)}` : `${t(from)} to ${t(to)}`;
}

/** "1 tonne", "3 tonnes"; in Telugu the unit as the city names it. */
export function unitsText(n: number, unit: string, unitTe?: string | null, te = false): string {
  return te && unitTe ? `${n} ${unitTe}` : `${n} ${unit}${n === 1 || !unit ? '' : 's'}`;
}

export function cityDay(v: string | null | undefined): string {
  return (v || '').slice(0, 10);
}

/** The day `n` days from today by this device's calendar, as yyyy-mm-dd. */
export function dayFrom(n: number, from = new Date()): string {
  const d = new Date(from.getFullYear(), from.getMonth(), from.getDate() + n);
  return isoDay(d);
}

export function isoDay(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** The first of the month `n` months from this one. */
export function monthFrom(n: number, from = new Date()): string {
  return isoDay(new Date(from.getFullYear(), from.getMonth() + n, 1));
}

/** Months as choices, from `first` to `last` counted from this month. */
export function monthOptions(first: number, last: number, short = false): AskOption[] {
  const out: AskOption[] = [];
  for (let i = first; first <= last ? i <= last : i >= last; i += first <= last ? 1 : -1) {
    const m = monthFrom(i);
    out.push({ value: short ? m.slice(0, 7) : m, text: monthText(m) });
  }
  return out;
}

/** The weeks of a month as rows of seven days, Monday first; days outside the month are null. */
export function monthGrid(month: string): (string | null)[][] {
  const [y, m] = month.split('-').map(Number);
  const blanks = (new Date(y, m - 1, 1).getDay() + 6) % 7, days = new Date(y, m, 0).getDate();
  const cells: (string | null)[] = [...Array(blanks).fill(null), ...Array.from({ length: days }, (_, i) => isoDay(new Date(y, m - 1, i + 1)))];
  while (cells.length % 7) cells.push(null);
  return Array.from({ length: cells.length / 7 }, (_, i) => cells.slice(i * 7, i * 7 + 7));
}

const TONES: Record<string, PjTone> = {
  ASKED: 'pending', OPEN: 'pending', WAITING: 'pending', FOUND: 'pending', PROPOSED: 'pending', SUBMITTED: 'pending', WORKING: 'pending', CONFIRMED: 'pending', AGREED: 'pending', TO_PAY: 'pending', DUE: 'pending',
  READY: 'pending', IN: 'info', COMING: 'info', REGISTERED: 'done', ACTIVE: 'done', PAID: 'done', BOOKED: 'done', PERMITTED: 'done', GIVEN: 'done', APPROVED: 'done', DONE: 'done', DECIDED: 'done',
  VERIFIED: 'done', VALID: 'done', NOW: 'done', RELEASED: 'done', SETTLED: 'done', ADDED: 'done', REFUSED: 'problem', RETURNED: 'problem', FAILED: 'problem', BOUNCED: 'problem',
};

/** A state's tag: late work is a problem whatever its state. */
export function stateTag(state: string, text: string, late = false): { tone: PjTone; text: string } {
  return late ? { tone: 'problem', text: `${text}, late` } : { tone: TONES[state] || 'neutral', text };
}

export const MODE_TEXT: Record<string, string> = { CASH: 'Cash', UPI: 'UPI', CARD: 'Card', CHEQUE: 'Cheque', DD: 'Demand draft', FASTAG: 'FASTag', ONLINE: 'Online' };
export const CHANNEL_TEXT: Record<string, string> = { FIELD: 'In the field', COUNTER: 'Counter', PORTAL: 'Online' };
export const CYCLE_TEXT: Record<string, string> = { MONTHLY: 'Every month', QUARTERLY: 'Every three months', YEARLY: 'Every year', DAILY: 'Every day' };
export const GROUP_TEXT: Record<string, string> = { HOME: 'Homes', SHOP: 'Shops', STAY: 'Places to stay', INSTITUTION: 'Institutions', INDUSTRY: 'Industry', VENDOR: 'Street vendors' };
export const BUCKET_TEXT: Record<string, string> = { CURRENT: 'This bill', ARREAR: 'Older dues', PENALTY: 'Late fee', FEE: 'One-time charges', ADVANCE: 'Paid in advance', DEPOSIT: 'Deposit held' };
export const PART_TEXT: Record<string, string> = {
  WASTE_CHARGE: 'Waste charge', VENDING_FEE: 'Vending fee', PICKUP_CHARGE: 'Pickup', SPACE_CHARGE: 'Booking', PARKING: 'Parking', PARKING_LEASE: 'Parking lease', ROAD_PERMIT: 'Road permit', DAMAGE: 'Damage',
  LATE_FEE: 'Late fee', SPOT_FINE: 'Fine', PARKING_FINE: 'Parking fine', CHEQUE_RETURN: 'Returned cheque', GST: 'GST', DEPOSIT: 'Deposit', ADVANCE: 'Paid in advance', REFUND: 'Refund', MISSED_REBATE: 'Days not collected',
  CONCESSION: 'Concession', WRITE_OFF: 'Write-off', CORRECTION: 'Correction',
};

export function modeOptions(modes: string[]): AskOption[] {
  return modes.map((m) => ({ value: m, text: MODE_TEXT[m] || m }));
}

/** The lines of a price as the server worked it out, for a form's foot. */
export function priceRows(rows: [string, UchMoney | null | undefined][], total?: [string, UchMoney]): AskPreview['rows'] {
  return [...rows.filter(([, v]) => num(v)).map(([label, v]) => ({ label, value: rupees(v) })), ...(total ? [{ label: total[0], value: rupees(total[1]), strong: true }] : [])];
}
