import { EMPTY, Observable, expand, reduce } from 'rxjs';
import { Page } from '../../core/models/ptx.model';
import { WaterService } from '../../core/services/water.service';
import { AssetKind, AssetStatus, FaultKind, SampleStatus, SupplyRow, TripService, TripStatus, WaterFault, WaterShutdown } from '../../core/models/water-network.model';
import { PjTone } from '../../shared/ui';
import { WEEKDAYS } from './call-utils';

/** Words, tags and small sums shared by the network, supply, losses, quality and vehicle screens (SRS WTR-FR-001, 022 to 027, 034). */

type Lang = 'en' | 'te';
export interface Tag { tone: PjTone; text: string }

/** Every row of a list, for a choice in a form: asks page after page, since a list answers with 100 at most. */
export function everyRow<T>(water: WaterService, path: string, query: Record<string, any> = {}): Observable<T[]> {
  const page = (skip: number) => water.get<Page<T>>(path, { ...query, skip, limit: 100 });
  return page(0).pipe(
    expand((p, i) => (p.items.length && (i + 1) * 100 < p.total ? page((i + 1) * 100) : EMPTY)),
    reduce((all, p) => [...all, ...p.items], [] as T[]),
  );
}

/** "1,234.5 kL"; nothing known is a dash. */
export function klText(kl: string | number | null | undefined): string {
  return kl == null || kl === '' ? '–' : `${Number(kl).toLocaleString('en-IN', { maximumFractionDigits: 1 })} kL`;
}

export function percentText(p: number | null | undefined): string {
  return p == null ? '–' : `${p.toLocaleString('en-IN', { maximumFractionDigits: 1 })}%`;
}

/** "2026-11" as "November 2026". */
export function monthName(month: string | null | undefined, style: 'long' | 'short' = 'long'): string {
  if (!month) return '';
  const [y, m] = month.split('-').map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString('en-IN', { month: style, year: style === 'long' ? 'numeric' : '2-digit' });
}

/** The last months that are over, newest first, as the value and words of a list. */
export function pastMonths(count = 12, withThis = false, now = new Date()): { value: string; label: string }[] {
  return Array.from({ length: count }, (_, i) => {
    const d = new Date(now.getFullYear(), now.getMonth() - i - (withThis ? 0 : 1), 1);
    const value = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
    return { value, label: monthName(value) };
  });
}

/** What each thing on the network looks like on the map: a letter as well as a colour, so neither carries the meaning alone. */
export const ASSET_LOOK: Record<AssetKind, { letter: string; token: string; icon: string }> = {
  PIPE: { letter: '', token: '--pj-water', icon: 'ri-route-line' },
  VALVE: { letter: 'V', token: '--pj-violet', icon: 'ri-equalizer-line' },
  BULK_METER: { letter: 'M', token: '--pj-navy', icon: 'ri-dashboard-3-line' },
  SAMPLING_POINT: { letter: 'S', token: '--pj-clear', icon: 'ri-test-tube-line' },
  HYDRANT: { letter: 'H', token: '--pj-svc-fnc', icon: 'ri-fire-line' },
  RESERVOIR: { letter: 'R', token: '--pj-water-deep', icon: 'ri-water-flash-line' },
  FILLING_POINT: { letter: 'F', token: '--pj-svc-eng', icon: 'ri-truck-line' },
  SEWER_LINE: { letter: '', token: '--pj-svc-swm', icon: 'ri-route-line' },
  MANHOLE: { letter: 'N', token: '--pj-svc-swm', icon: 'ri-focus-3-line' },
  PLANT: { letter: 'T', token: '--pj-svc-prk', icon: 'ri-recycle-line' },
};

/** The kinds drawn as a line. */
export const isLine = (kind: string) => kind === 'PIPE' || kind === 'SEWER_LINE';

/** A colour of the design system, for the map's canvas. */
export function tokenColour(token: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(token).trim() || 'gray';
}

export function assetTag(status: AssetStatus): Tag {
  return status === 'WORKING' ? { tone: 'done', text: 'Working' } : status === 'NOT_WORKING' ? { tone: 'problem', text: 'Not working' } : { tone: 'neutral', text: 'Taken out' };
}

export const FAULT_WORDS: Record<FaultKind, string> = { LEAK: 'Leak', BURST: 'Burst', ILLEGAL: 'Illegal connection' };

export function faultTag(f: Pick<WaterFault, 'open' | 'late' | 'status'>): Tag {
  if (f.late) return { tone: 'problem', text: 'Late' };
  if (f.open) return { tone: 'pending', text: f.status === 'IN_PROGRESS' ? 'Being repaired' : f.status === 'INSPECTED' ? 'To decide' : f.status === 'REPORTED' ? 'To inspect' : 'Open' };
  const done: Record<string, string> = { REGULARISED: 'Made legal', DISCONNECTED: 'Cut off', CLOSED_NO_ISSUE: 'Nothing wrong' };
  return { tone: 'done', text: done[f.status] || 'Repaired' };
}

export function shutdownTag(s: Pick<WaterShutdown, 'state'>): Tag {
  switch (s.state) {
    case 'COMING': return { tone: 'info', text: 'Coming' };
    case 'NOW': return { tone: 'pending', text: 'No water now' };
    case 'NOT_CLOSED': return { tone: 'problem', text: 'Past its end' };
    case 'OVER': return { tone: 'done', text: 'Over' };
    default: return { tone: 'neutral', text: 'Called off' };
  }
}

export function sampleTag(s: SampleStatus): Tag {
  return s === 'PASSED' ? { tone: 'done', text: 'Safe' } : s === 'FAILED' ? { tone: 'problem', text: 'Failed' } : { tone: 'pending', text: 'At the laboratory' };
}

export const TRIP_SERVICES: { code: TripService; en: string; te: string; doneEn: string; icon: string; subEn: string; subTe: string }[] = [
  { code: 'TANKER', en: 'Water tanker', te: 'నీటి ట్యాంకర్', doneEn: 'Delivered', icon: 'ri-truck-line', subEn: 'Drinking water brought to you', subTe: 'మీ ఇంటికి తాగునీరు' },
  { code: 'DESLUDGING', en: 'Septic tank emptying', te: 'సెప్టిక్ ట్యాంక్ శుభ్రత', doneEn: 'Emptied', icon: 'ri-recycle-line', subEn: 'By a licensed operator', subTe: 'లైసెన్స్ పొందిన సంస్థ ద్వారా' },
  { code: 'JETTING', en: 'Sewer line cleaning', te: 'మురుగు కాలువ శుభ్రత', doneEn: 'Cleaned', icon: 'ri-drop-line', subEn: 'A blocked line from your house', subTe: 'మీ ఇంటి నుండి మూసుకుపోయిన లైను' },
];

export function tripWord(service: TripService, lang: Lang = 'en'): string {
  const s = TRIP_SERVICES.find((x) => x.code === service)!;
  return lang === 'te' ? s.te : s.en;
}

const TRIP_TAGS: Record<TripStatus, { tone: PjTone; en: string; te: string }> = {
  TO_PAY: { tone: 'pending', en: 'To be paid', te: 'చెల్లించాలి' },
  BOOKED: { tone: 'info', en: 'Booked', te: 'బుక్ అయింది' },
  SENT: { tone: 'info', en: 'Vehicle chosen', te: 'వాహనం కేటాయించారు' },
  ON_WAY: { tone: 'pending', en: 'On its way', te: 'దారిలో ఉంది' },
  COLLECTED: { tone: 'pending', en: 'Going to the plant', te: 'ప్లాంట్‌కు వెళుతోంది' },
  DONE: { tone: 'done', en: 'Done', te: 'పూర్తయింది' },
  CANCELLED: { tone: 'neutral', en: 'Cancelled', te: 'రద్దయింది' },
};

export function tripTag(t: { status: TripStatus; late?: boolean }, lang: Lang = 'en'): Tag {
  const x = TRIP_TAGS[t.status];
  if (t.late && lang === 'en') return { tone: 'problem', text: `Late: ${x.en.toLowerCase()}` };
  return { tone: t.late ? 'problem' : x.tone, text: lang === 'te' ? x.te : x.en };
}

const DAYS_TE = ['సోమ', 'మంగళ', 'బుధ', 'గురు', 'శుక్ర', 'శని', 'ఆది'];

/** One line of a timetable: "Mon, Wed, Fri". */
export function daysText(weekdays: number[], lang: Lang = 'en'): string {
  if (weekdays.length === 7) return lang === 'te' ? 'ప్రతి రోజు' : 'Every day';
  return [...weekdays].sort((a, b) => a - b).map((d) => (lang === 'te' ? DAYS_TE[d] : WEEKDAYS[d].en)).join(', ');
}

/** "06:00" as "6:00 am". */
export function clockText(hhmm: string): string {
  const [h, m] = hhmm.split(':').map(Number);
  return `${h % 12 || 12}:${String(m).padStart(2, '0')} ${h < 12 ? 'am' : 'pm'}`;
}

export function rowText(r: SupplyRow, lang: Lang = 'en'): string {
  return `${daysText(r.weekdays, lang)}, ${clockText(r.from)} ${lang === 'te' ? '-' : 'to'} ${clockText(r.to)}`;
}

/** "Ward 14 · Subedari", or a dash. */
export function wardOf(x: { wardNumber: number | null | undefined; wardName?: string | null }): string {
  return x.wardNumber == null ? '–' : `Ward ${x.wardNumber}${x.wardName ? ` · ${x.wardName}` : ''}`;
}
