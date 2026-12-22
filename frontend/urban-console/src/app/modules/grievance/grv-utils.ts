import { HttpErrorResponse } from '@angular/common/http';
import { GrvHappiness, GrvTicket } from '../../core/models/grv.model';
import { duration, plural } from '../../shared/format/pj-format';
import { PjTone } from '../../shared/ui';

export { compressPhoto, currentPosition, dataUrlToBlob } from '../water/water-utils';

type Lang = 'en' | 'te';
const L = (lang: Lang, en: string, te: string) => (lang === 'te' ? te : en);

/** The server's message, or a plain sentence for the common failures. */
export function grvErrorText(err: unknown): string {
  const e = err as HttpErrorResponse;
  if (e && e.status === 0) return 'Cannot reach the server. Check the connection and try again.';
  const detail = e?.error?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((d: any) => d.msg?.replace(/^Value error, /, '') || '').filter(Boolean).join(' ');
  if (e?.status === 403) return 'Your role does not allow this.';
  return e?.message || 'Something went wrong. Please try again.';
}

/** The API's times are UTC without a zone mark; read them as UTC so a due time is not shifted by 5½ hours. */
export function utc(value: string | null | undefined): Date | null {
  if (!value) return null;
  const v = /[zZ]|[+-]\d{2}:?\d{2}$/.test(value) ? value : `${value}Z`;
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? null : d;
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** "3 Dec 2026". */
export function dayText(value: string | null | undefined): string {
  const d = utc(value);
  return d ? `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}` : '–';
}

/** "3 Dec, 4:30 pm" (the year only when it is not this year). */
export function whenText(value: string | null | undefined): string {
  const d = utc(value);
  if (!d) return '–';
  const h = d.getHours();
  const time = `${h % 12 === 0 ? 12 : h % 12}:${String(d.getMinutes()).padStart(2, '0')} ${h < 12 ? 'am' : 'pm'}`;
  const year = d.getFullYear() === new Date().getFullYear() ? '' : ` ${d.getFullYear()}`;
  return `${d.getDate()} ${MONTHS[d.getMonth()]}${year}, ${time}`;
}

const OPEN = ['OPEN', 'ASSIGNED', 'IN_PROGRESS', 'REOPENED'];

export function isOpen(t: Pick<GrvTicket, 'status'>): boolean {
  return OPEN.includes(t.status);
}

/** The state of a complaint as one word and a tone. An open one past its time limit is "Late". */
export function grvTag(t: Pick<GrvTicket, 'status' | 'late'> & { closeReason?: string | null }, lang: Lang = 'en'): { tone: PjTone; text: string } {
  if (isOpen(t) && t.late) return { tone: 'problem', text: L(lang, 'Late', 'ఆలస్యం') };
  switch (t.status) {
    case 'OPEN': return { tone: 'pending', text: L(lang, 'Received', 'అందింది') };
    case 'ASSIGNED': return { tone: 'pending', text: L(lang, 'With the team', 'బృందానికి ఇచ్చారు') };
    case 'IN_PROGRESS': return { tone: 'info', text: L(lang, 'Being fixed', 'పనిలో ఉంది') };
    case 'REOPENED': return { tone: 'pending', text: L(lang, 'Reopened', 'మళ్లీ తెరిచారు') };
    case 'RESOLVED': return { tone: 'done', text: L(lang, 'Fixed', 'పరిష్కరించారు') };
    case 'CLOSED': if (t.closeReason === 'NO_RESPONSE') return { tone: 'neutral', text: L(lang, 'Closed without feedback', 'అభిప్రాయం లేకుండా మూసివేశారు') };
      return { tone: 'done', text: L(lang, 'Closed', 'మూసివేశారు') };
    case 'REJECTED': return { tone: 'neutral', text: L(lang, 'Not taken up', 'స్వీకరించలేదు') };
    case 'MERGED': return { tone: 'neutral', text: L(lang, 'Joined to another', 'మరొకదానితో కలిపారు') };
    default: return { tone: 'neutral', text: t.status };
  }
}

/** "Due in 5 hours", "2 days late", "Fixed in time". */
export function dueText(t: GrvTicket, lang: Lang = 'en'): string {
  if (!isOpen(t)) {
    if (t.resolvedAt) return t.resolvedWithinSla ? L(lang, 'Fixed in time', 'సమయానికి పరిష్కారం') : L(lang, 'Fixed late', 'ఆలస్యంగా పరిష్కారం');
    return '–';
  }
  const h = t.hoursLeft ?? 0;
  if (h < 0) return L(lang, `${duration(-h)} late`, `${duration(-h)} ఆలస్యం`);
  return L(lang, `Due in ${duration(h)}`, `${duration(h)}లో`);
}

const CHANNELS: { [c: string]: [string, string] } = {
  PORTAL: ['Online', 'ఆన్‌లైన్'], APP: ['Mobile app', 'మొబైల్ యాప్'], WALK_IN: ['At the counter', 'కౌంటర్ వద్ద'],
  CALL_CENTRE: ['By phone', 'ఫోన్ ద్వారా'], WHATSAPP: ['WhatsApp', 'వాట్సాప్'], EMAIL: ['E-mail', 'ఇ-మెయిల్'],
  LETTER: ['Letter', 'లేఖ'], SOCIAL_MEDIA: ['Social media', 'సోషల్ మీడియా'],
};

export function channelText(c: string, lang: Lang = 'en'): string {
  const x = CHANNELS[c];
  return x ? L(lang, x[0], x[1]) : (c || '').toLowerCase().replace(/_/g, ' ');
}

export function priorityText(p: string, lang: Lang = 'en'): string {
  return p === 'URGENT' ? L(lang, 'Urgent', 'అత్యవసరం') : p === 'HIGH' ? L(lang, 'High', 'అధికం') : L(lang, 'Normal', 'సాధారణ');
}

/** What happened at a step of the timeline, in plain words. */
const ACTIONS: { [a: string]: [string, string] } = {
  RECEIVED: ['Received', 'అందింది'], CLASSIFIED: ['Sorted', 'వర్గీకరించారు'], ASSIGNED: ['Given to the team', 'బృందానికి ఇచ్చారు'],
  REASSIGNED: ['Given to someone else in the team', 'బృందంలో మరొకరికి ఇచ్చారు'],
  STARTED: ['Work started', 'పని ప్రారంభమైంది'], RESOLVED: ['Marked fixed', 'పరిష్కరించారు'], TRANSFERRED: ['Sent to another department', 'మరో విభాగానికి పంపారు'],
  PRIORITY: ['Priority changed', 'ప్రాధాన్యత మార్చారు'], REJECTED: ['Closed without action', 'చర్య లేకుండా మూసివేశారు'],
  MOVED_UP: ['Moved to a higher level', 'పై స్థాయికి పంపారు'],
  PHOTO_BEFORE: ['Photo from before the work added', 'పనికి ముందు ఫోటో జత చేశారు'], PLACE_CORRECTED: ['Place corrected', 'స్థలం సరిచేశారు'],
  MERGED: ['Joined to another complaint', 'మరో ఫిర్యాదుతో కలిపారు'], JOINED: ['Another complaint joined', 'మరో ఫిర్యాదు కలిపారు'],
  NOTE: ['Note', 'గమనిక'], REOPENED: ['Reopened', 'మళ్లీ తెరిచారు'], ESCALATED: ['Moved up to a senior officer', 'ఉన్నతాధికారికి పంపారు'],
  MORE_TIME_ASKED: ['More time asked', 'అదనపు సమయం కోరారు'], MORE_TIME_GIVEN: ['More time given', 'అదనపు సమయం ఇచ్చారు'],
  MORE_TIME_REFUSED: ['More time refused', 'అదనపు సమయం నిరాకరించారు'], RATED: ['Citizen confirmed it is fixed', 'పరిష్కారమైందని పౌరుడు నిర్ధారించారు'],
  CHECKED: ['Quality check', 'నాణ్యత తనిఖీ'], CLOSED: ['Closed', 'మూసివేశారు'],
  PAST_LAW: ['Past the law’s limit', 'చట్టపరమైన గడువు దాటింది'], LAW_PENALTY: ['Penalty under the law', 'చట్టం ప్రకారం జరిమానా'],
  SORTED: ['Described more closely', 'మరింత స్పష్టంగా వర్గీకరించారు'],
  PETITION: ['Petition', 'అర్జీ'], HEARING_SET: ['Hearing set', 'విచారణ తేదీ ఇచ్చారు'], HEARING_CANCELLED: ['Hearing cancelled', 'విచారణ రద్దయింది'],
  HEARD: ['Heard', 'విన్నారు'], NOT_HEARD: ['Not heard', 'విచారణకు రాలేదు'], REPORT_ASKED: ['Report asked for', 'నివేదిక కోరారు'], REPORT_SENT: ['Report sent', 'నివేదిక పంపారు'],
  REPORT_RETURNED: ['Report sent back', 'నివేదిక తిప్పి పంపారు'], REPORT_ACCEPTED: ['Report accepted', 'నివేదిక ఆమోదించారు'],
  HANDED_OVER: ['Sent to the team that does the work', 'పని చేసే బృందానికి పంపారు'], NUMBER_NEEDED: ['A number is needed', 'సంఖ్య అవసరం'],
  PROPERTY_FOUND: ['Property found', 'ఆస్తి గుర్తించారు'], SENT_BACK: ['Sent back to the grievance desk', 'ఫిర్యాదుల విభాగానికి తిప్పి పంపారు'], AREA_PROBLEM: ['A problem in the whole area', 'ప్రాంతమంతా సమస్య'],
  POSSIBLE_REPEAT: ['Looks like a repeat', 'పునరావృతంలా ఉంది'],
};

export function actionText(a: string, lang: Lang = 'en'): string {
  const x = ACTIONS[a];
  return x ? L(lang, x[0], x[1]) : (a || '').toLowerCase().replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());
}

/** "120 m away". */
export function distanceText(m: number | null | undefined): string {
  if (m === null || m === undefined) return '';
  return m < 1000 ? `${Math.round(m)} m away` : `${(m / 1000).toFixed(1)} km away`;
}

/** The three answers to "how do you feel about it?", happiest first. */
export const HAPPINESS: { level: GrvHappiness; en: string; te: string; icon: string }[] = [
  { level: 'HAPPY', en: 'Happy', te: 'సంతోషం', icon: 'ri-emotion-happy-line' },
  { level: 'NEUTRAL', en: 'Neither', te: 'పర్వాలేదు', icon: 'ri-emotion-normal-line' },
  { level: 'UNHAPPY', en: 'Unhappy', te: 'అసంతృప్తి', icon: 'ri-emotion-unhappy-line' },
];

export function happinessText(level: GrvHappiness | null | undefined, lang: Lang = 'en'): string {
  const x = HAPPINESS.find((h) => h.level === level);
  return x ? L(lang, x.en, x.te) : '–';
}

/** Metres between two points on the ground, as the server measures it closely enough to warn before sending. */
export function metresBetween(aLat: number, aLng: number, bLat: number, bLng: number): number {
  const rad = Math.PI / 180;
  const h = Math.sin(((bLat - aLat) * rad) / 2) ** 2 + Math.cos(aLat * rad) * Math.cos(bLat * rad) * Math.sin(((bLng - aLng) * rad) / 2) ** 2;
  return 2 * 6371000 * Math.asin(Math.sqrt(h));
}

export { duration, plural };
