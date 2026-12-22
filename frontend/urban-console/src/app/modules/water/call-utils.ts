import { CallPriority, WaterComplaint } from '../../core/models/water.model';
import { PjTone } from '../../shared/ui';
import { dateText, plural } from '../../shared/format/pj-format';
export { metresBetween, whenText } from '../grievance/grv-utils';

/** Words and small sums shared by the calls for service, crews and area incidents (SRS WTR-FR-028 to 030). */

export const PRIORITIES: { value: CallPriority; en: string }[] = [
  { value: 'EMERGENCY', en: 'Emergency' }, { value: 'HIGH', en: 'High' }, { value: 'MEDIUM', en: 'Medium' }, { value: 'LOW', en: 'Low' }, { value: 'SERVICE', en: 'Service request' },
];

export function callPriorityText(p: string): string {
  return PRIORITIES.find((x) => x.value === p)?.en || p;
}

export function callPriorityTone(p: string): PjTone {
  return p === 'EMERGENCY' ? 'problem' : p === 'HIGH' ? 'pending' : 'neutral';
}

/** What a complaint is about: the line of the call-for-service list, or the broad type of an older one. */
export function callName(c: Pick<WaterComplaint, 'callNameEn' | 'callNameTe' | 'complaintType'>, lang: string, t: (key: string) => string): string {
  return (lang === 'te' ? c.callNameTe : c.callNameEn) || c.callNameEn || t(c.complaintType);
}

/** "12 hours", "3 days". */
export function hoursText(hours: number | null | undefined): string {
  if (!hours) return '–';
  return hours >= 48 && hours % 24 === 0 ? plural(hours / 24, 'day') : plural(hours, 'hour');
}

/** "45 min", "3 h 20 min", "2 days 4 h". */
export function minutesText(m: number): string {
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  if (h < 24) return m % 60 ? `${h} h ${m % 60} min` : `${h} h`;
  return h % 24 ? `${plural(Math.floor(h / 24), 'day')} ${h % 24} h` : plural(h / 24, 'day');
}

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
export const WEEKDAYS = DAYS.map((en, value) => ({ value, en }));

/** "Every day, day and night", "Mon to Fri, 08:00 to 16:00". */
export function dutyText(k: { weekdays: number[]; startsAt: string; endsAt: string }): string {
  const d = [...k.weekdays].sort((a, b) => a - b);
  const run = d.length > 2 && d[d.length - 1] - d[0] === d.length - 1;
  const days = d.length === 7 ? 'Every day' : run ? `${DAYS[d[0]]} to ${DAYS[d[d.length - 1]]}` : d.map((x) => DAYS[x]).join(', ');
  return `${days}, ${k.startsAt === k.endsAt ? 'day and night' : `${k.startsAt} to ${k.endsAt}`}`;
}

/** "Wards 14, 22", or "Every ward" when none is named. */
export function wardsText(numbers: (number | null | undefined)[]): string {
  return numbers.length ? `${numbers.length === 1 ? 'Ward' : 'Wards'} ${numbers.join(', ')}` : 'Every ward';
}

/** The value of a date and time field a number of hours from now, in the device's own time. */
export function localInput(hoursAhead: number): string {
  const d = new Date(Date.now() + hoursAhead * 3600_000);
  const two = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}T${two(d.getHours())}:${two(d.getMinutes())}`;
}

export { dateText, plural };
