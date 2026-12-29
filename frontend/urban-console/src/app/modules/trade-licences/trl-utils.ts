import { PjTone } from '../../shared/ui';
import { dateText, moneyWhole } from '../../shared/format/pj-format';
import {
  TrlAppStatus, TrlBasis, TrlCategory, TrlCheckState, TrlClock, TrlLets, TrlRisk, TrlStatus, TrlTradeRow, TrlWorking, TrlYear,
} from '../../core/models/trl.model';

export { errorText } from '../property-tax/ptx-utils';

const rateFormat = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const whole = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 });

/** "₹1.50 a sq ft", "₹150 a bed", "₹50 a day". */
export function rateText(rate: number, basis: TrlBasis | 'TEMPORARY' | null | undefined, unit: string | null | undefined): string {
  if (basis === 'TEMPORARY') return `${moneyWhole(rate)} a day`;
  if (basis === 'PER_UNIT') return `${moneyWhole(rate)} a ${unit || 'unit'}`;
  return `₹${rateFormat.format(rate)} a sq ft`;
}

/** "180 sq ft", "42 beds", "7 days". */
export function quantityText(w: Pick<TrlWorking, 'basis' | 'quantity'>, unit: string | null | undefined): string {
  if (w.basis === 'TEMPORARY') return `${whole.format(w.quantity)} ${w.quantity === 1 ? 'day' : 'days'}`;
  if (w.basis === 'PER_UNIT') return `${whole.format(w.quantity)} ${w.quantity === 1 ? unit || 'unit' : `${unit || 'unit'}s`}`;
  return `${whole.format(w.quantity)} sq ft`;
}

/** The register's status column: a word, a tone and one line under it. */
export function statusOf(row: Pick<TrlTradeRow, 'status' | 'validTo' | 'owes' | 'thisYear'>): { tone: PjTone; text: string; sub: string } {
  switch (row.status as TrlStatus) {
    case 'NOT_RENEWED':
      return { tone: 'problem', text: 'Not renewed', sub: row.owes ? `owes ${moneyWhole(row.owes)}` : 'ended' };
    case 'CLOSED':
      return { tone: 'neutral', text: 'Closed', sub: '' };
    case 'SUSPENDED':
      return { tone: 'pending', text: 'Suspended', sub: '' };
    case 'CANCELLED':
      return { tone: 'neutral', text: 'Cancelled', sub: '' };
    default:
      return row.thisYear?.outcome === 'NEW'
        ? { tone: 'info', text: 'New', sub: row.thisYear.paidOn ? `since ${shortDate(row.thisYear.paidOn)}` : '' }
        : { tone: 'done', text: 'In force', sub: row.validTo ? `to ${dateText(row.validTo)}` : '' };
  }
}

/** "12 Dec": a date this year, short. */
export function shortDate(value: string): string {
  return dateText(value).replace(/ \d{4}$/, '');
}

/** One licence year in words: "On time", "25% more", "Not renewed". */
export function outcomeText(y: Pick<TrlYear, 'outcome' | 'latePercent'>): string {
  if (y.outcome === 'NEW') return 'First licence';
  if (y.outcome === 'ON_TIME') return 'On time';
  if (y.outcome === 'LATE') return `${y.latePercent}% more`;
  return 'Not renewed';
}

/** The year strip's cell class. */
export function yearTone(y: Pick<TrlYear, 'outcome' | 'latePercent'>): string {
  if (y.outcome === 'NEW') return 'new';
  if (y.outcome === 'ON_TIME') return 'ok';
  if (y.outcome === 'NOT_RENEWED') return 'none';
  return y.latePercent >= 50 ? 'late-hi' : 'late';
}

export const RISK_TEXT: Record<TrlRisk, string> = { LOW: 'Low risk', MEDIUM: 'Medium risk', HIGH: 'High risk' };

/** How a licence for this trade is decided. */
export function decideText(c: Pick<TrlCategory, 'isGeneral' | 'decideDays'>): string {
  return c.isGeneral ? 'Issued on payment' : `Inspection first, within ${c.decideDays} ${c.decideDays === 1 ? 'day' : 'days'}`;
}

export const PAY_MODE: Record<string, string> = { UPI: 'by UPI', CARD: 'by card', NETBANKING: 'by net banking', CASH: 'in cash at the counter' };

/** The desk's words for where an application stands, and its tag's tone. */
export function appStatusOf(status: TrlAppStatus): { tone: PjTone; text: string } {
  switch (status) {
    case 'WITH_DESK':
      return { tone: 'pending', text: 'With the desk' };
    case 'PAYMENT_DUE':
      return { tone: 'info', text: 'Fee to pay' };
    case 'RETURNED':
      return { tone: 'pending', text: 'Sent back' };
    case 'REJECTED':
      return { tone: 'problem', text: 'Rejected' };
    default:
      return { tone: 'done', text: 'Licence issued' };
  }
}

/** "3 days left", "Due today", "2 days late". */
export function clockText(c: TrlClock): string {
  if (c.daysLeft < 0) return `${-c.daysLeft} ${c.daysLeft === -1 ? 'day' : 'days'} late`;
  if (c.daysLeft === 0) return 'Due today';
  return `${c.daysLeft} ${c.daysLeft === 1 ? 'day' : 'days'} left`;
}

/** What a check's state is called on the sheet. */
export const CHECK_TEXT: Record<TrlCheckState, { text: string; tone: PjTone; icon: string }> = {
  ok: { text: 'Clear', tone: 'done', icon: 'ri-checkbox-circle-line' },
  wait: { text: 'Look at this', tone: 'pending', icon: 'ri-error-warning-line' },
  bad: { text: 'Problem', tone: 'problem', icon: 'ri-close-circle-line' },
  na: { text: 'Not needed', tone: 'neutral', icon: 'ri-subtract-line' },
  info: { text: 'For your note', tone: 'info', icon: 'ri-information-line' },
};

/** "1 Jul": a late-fee step's first day, from its "MM-DD". */
export function stepDay(monthDay: string): string {
  const [m, d] = monthDay.split('-').map(Number);
  return `${d} ${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][m - 1]}`;
}

/** Why a renewal costs more today: "From 1 Jul the late fee is 50% of the fee." */
export function lateReason(steps: { from: string; percent: number }[] | undefined, percent: number | undefined): string {
  if (!percent) return '';
  const step = (steps ?? []).find((s) => s.percent === percent);
  return step ? `From ${stepDay(step.from)} the late fee is ${percent}% of the fee.` : `The late fee is ${percent}% of the fee.`;
}

/** The icon of each record that can say a trade runs at a place (TRL-T13). */
export const SOURCE_ICON: Record<string, string> = {
  PROPERTY_TAX: 'ri-building-2-line', POWER: 'ri-flashlight-line', PHOTO: 'ri-camera-line', COMPLAINT: 'ri-chat-3-line', ONLINE: 'ri-global-line',
};

/** "25% within 15 days of the notice, 50% after": the one-time penalty for trading without a licence. */
export function penaltyText(steps: { withinDays?: number; percent: number }[]): string {
  if (!steps.length) return '';
  return steps.map((s, i) => (s.withinDays !== undefined ? `${s.percent}% within ${s.withinDays} days of the notice` : i ? `${s.percent}% after` : `${s.percent}%`)).join(', ');
}

/** "Women" becomes "women" inside a sentence, but "SC and ST vendors" keeps its capitals. */
export function inSentence(label: string): string {
  return /^[A-Z]{2}/.test(label) ? label : label.charAt(0).toLowerCase() + label.slice(1);
}

/** What a small enterprise or a startup is let off, in one sentence; empty when nothing. */
export function letsText(l: TrlLets, atOnce: boolean, percent: number): string {
  const said = [
    ...(atOnce ? ['the licence is issued the moment you pay, on your own word'] : []),
    ...(l.noVisitYears ? [`there are no routine visits for the first ${l.noVisitYears === 1 ? 'year' : `${l.noVisitYears} years`}`] : []),
    ...(l.concession && percent ? [`the fee is ${percent}% less`] : []),
  ];
  if (!said.length) return '';
  return `With this number, ${said.length > 1 ? `${said.slice(0, -1).join(', ')} and ${said[said.length - 1]}` : said[0]}.`;
}

const BASE36 = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ';

/** A GST number as the certificate prints it: capitals, no spaces. */
export function cleanGstin(value: string | null | undefined): string {
  return (value || '').replace(/\s+/g, '').toUpperCase();
}

/**
 * Why a GST number cannot be right, or an empty string: its shape and its check character, as Finance checks a supplier's.
 * The server also checks that it is for the city's own state.
 */
export function gstinProblem(gstin: string): string {
  if (!/^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/.test(gstin)) return 'A GST number has 15 characters, such as 36ABCPK1234F1Z6.';
  let total = 0;
  for (let i = 0; i < 14; i++) {
    const product = BASE36.indexOf(gstin[i]) * (i % 2 === 0 ? 1 : 2);
    total += Math.floor(product / 36) + (product % 36);
  }
  return BASE36[(36 - (total % 36)) % 36] === gstin[14] ? '' : 'The last character of the GST number does not match the rest. Check it against the GST certificate.';
}
