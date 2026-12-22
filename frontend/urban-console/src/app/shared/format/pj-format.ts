/**
 * PUROJAS number and date formatting — the one place screens turn values into words (docs/PUROJAS_DESIGN_SYSTEM.md,
 * section 6). Indian lakh/crore grouping throughout; short amounts on overviews, whole rupees in staff tables, exact
 * paise only where money changes hands; whole percentages; durations in words; dates as "13 Dec 2026".
 */

export type PjLang = 'en' | 'te';

const EMPTY = '—';
const MINUS = '−'; // U+2212, the typographic minus

const group0 = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 });
const group1 = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 0, maximumFractionDigits: 1 });
const group2 = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function isNumber(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

/** Rounds half away from zero to `places` decimals, without binary drift (1.005 -> 1.01). */
export function roundTo(value: number, places = 0): number {
  const f = 10 ** places;
  return (Math.sign(value) * Math.round((Math.abs(value) + Number.EPSILON) * f)) / f;
}

function signed(value: number, text: string): string {
  return value < 0 ? `${MINUS}${text}` : text;
}

// ---- money -------------------------------------------------------------------------------------------------------------

/**
 * Overviews and figures: below ₹1,00,000 whole rupees; from ₹1,00,000 in lakh with one decimal; from ₹1 crore in crore
 * with one decimal; a trailing ".0" is dropped. Thresholds apply after rounding, so ₹99,999.60 shows as ₹1 L.
 * Examples: 27456 -> "₹27,456", 191067 -> "₹1.9 L", 200000 -> "₹2 L", 27000000 -> "₹2.7 Cr".
 */
export function moneyShort(amount: number | null | undefined): string {
  if (!isNumber(amount)) return EMPTY;
  const rupees = roundTo(Math.abs(amount));
  let text: string;
  if (rupees < 100000) {
    text = `₹${group0.format(rupees)}`;
  } else {
    const lakh = roundTo(rupees / 100000, 1);
    if (lakh < 100) {
      text = `₹${group1.format(lakh)} L`;
    } else {
      text = `₹${group1.format(roundTo(rupees / 10000000, 1))} Cr`;
    }
  }
  return signed(amount, text);
}

/** Staff tables: whole rupees with Indian grouping. 18726.81 -> "₹18,727". */
export function moneyWhole(amount: number | null | undefined): string {
  if (!isNumber(amount)) return EMPTY;
  return signed(amount, `₹${group0.format(roundTo(Math.abs(amount)))}`);
}

/** Where money changes hands (bills, receipts, payments, the amount due in a record panel): exact to the paisa. */
export function moneyExact(amount: number | null | undefined): string {
  if (!isNumber(amount)) return EMPTY;
  return signed(amount, `₹${group2.format(roundTo(Math.abs(amount), 2))}`);
}

export type PjMoneyStyle = 'short' | 'whole' | 'exact';

export function money(amount: number | null | undefined, style: PjMoneyStyle = 'whole'): string {
  return style === 'short' ? moneyShort(amount) : style === 'exact' ? moneyExact(amount) : moneyWhole(amount);
}

/** Credit held is said in words, never with a minus sign: "₹500.00 in advance". */
export function inAdvance(amount: number | null | undefined, style: PjMoneyStyle = 'exact'): string {
  if (!isNumber(amount)) return EMPTY;
  return `${money(Math.abs(amount), style)} in advance`;
}

// ---- percentages, durations, quantities, plurals ------------------------------------------------------------------------

/**
 * Whole percentages. A value above 0 and below 1 reads "under 1%"; a value at or above 99.5 but below 100 reads "99%",
 * so nothing claims to be complete before it is. Input is a percentage (84.48), not a ratio.
 */
export function percent(value: number | null | undefined): string {
  if (!isNumber(value)) return EMPTY;
  if (value > 0 && value < 1) return 'under 1%';
  if (value >= 99.5 && value < 100) return '99%';
  return `${signed(value, group0.format(roundTo(Math.abs(value))))}%`;
}

/** "1 bill", "5 bills"; pass the plural when it is not the word plus "s". */
export function plural(count: number, one: string, many = `${one}s`): string {
  return `${group0.format(count)} ${count === 1 ? one : many}`;
}

/**
 * A length of time in whole units, rounded down so it never overstates: under an hour in minutes, under a day in hours,
 * otherwise in days. 510.4 -> "21 days", 3.6 -> "3 hours", 0.75 -> "45 minutes".
 */
export function duration(hours: number | null | undefined): string {
  if (!isNumber(hours) || hours < 0) return EMPTY;
  if (hours < 1) return plural(Math.max(1, Math.floor(hours * 60)), 'minute');
  if (hours < 24) return plural(Math.floor(hours), 'hour');
  return plural(Math.floor(hours / 24), 'day');
}

/** Water use, one decimal with its unit: 14.67 -> "14.7 kL". */
export function kilolitres(value: number | null | undefined): string {
  if (!isNumber(value)) return EMPTY;
  return `${new Intl.NumberFormat('en-IN', { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(roundTo(value, 1))} kL`;
}

// ---- dates and times ----------------------------------------------------------------------------------------------------

const MONTHS_EN = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/**
 * A Date from a Date, a timestamp or an ISO string. A date-only string ("2026-12-13") is read as that calendar day on
 * the device, not as UTC midnight, so it never shifts to the day before. A server timestamp without a zone
 * ("2026-12-22T20:50:59") is in UTC, so it is read as UTC: 2:20 am on the 23rd in India.
 */
export function toDate(value: Date | string | number | null | undefined): Date | null {
  if (value === null || value === undefined || value === '') return null;
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value;
  if (typeof value === 'string') {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value.trim());
    if (m) {
      const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
      return d.getMonth() === Number(m[2]) - 1 ? d : null;
    }
    if (/T\d{2}:\d{2}:\d{2}(\.\d+)?$/.test(value)) value = `${value}Z`;
  }
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
}

function monthName(d: Date, lang: PjLang): string {
  return lang === 'te' ? new Intl.DateTimeFormat('te-IN', { month: 'short' }).format(d) : MONTHS_EN[d.getMonth()];
}

/** "13 Dec 2026" (Telugu month names on Telugu screens). */
export function dateText(value: Date | string | number | null | undefined, lang: PjLang = 'en'): string {
  const d = toDate(value);
  return d ? `${d.getDate()} ${monthName(d, lang)} ${d.getFullYear()}` : EMPTY;
}

/** "Dec 2026". */
export function monthText(value: Date | string | number | null | undefined, lang: PjLang = 'en'): string {
  const d = toDate(value);
  return d ? `${monthName(d, lang)} ${d.getFullYear()}` : EMPTY;
}

/** "Oct 2026 – Mar 2027". */
export function monthRange(from: Date | string | number | null | undefined, to: Date | string | number | null | undefined,
  lang: PjLang = 'en'): string {
  return `${monthText(from, lang)} – ${monthText(to, lang)}`;
}

/** The financial year (April to March) a date falls in: 13 Dec 2026 -> "2026–27", 10 Mar 2026 -> "2025–26". */
export function financialYear(value: Date | string | number | null | undefined): string {
  const d = toDate(value);
  if (!d) return EMPTY;
  const start = d.getMonth() >= 3 ? d.getFullYear() : d.getFullYear() - 1;
  return `${start}–${String((start + 1) % 100).padStart(2, '0')}`;
}

/** "4:30 pm", "12:05 am". */
export function timeText(value: Date | string | number | null | undefined): string {
  const d = toDate(value);
  if (!d) return EMPTY;
  const h = d.getHours();
  return `${h % 12 === 0 ? 12 : h % 12}:${String(d.getMinutes()).padStart(2, '0')} ${h < 12 ? 'am' : 'pm'}`;
}
