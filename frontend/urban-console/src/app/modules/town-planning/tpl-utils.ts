import { TplChoice, TplOptions, TplShape, TplVerdict } from '../../core/models/tpl.model';
import { AskOption } from '../../shared/register';
import { PjTone } from '../../shared/ui';

// the plain helpers are the same as in User Charges
export { MODE_TEXT, dayFrom, ifAny, modeOptions, num, rupees, rupeesShort } from '../user-charges/uch-utils';

export function can(o: TplOptions | null | undefined, ...keys: string[]): boolean {
  return !!o && keys.some((k) => o.can.includes(k));
}

export function optionsOf(list: TplChoice[] | undefined, te = false): AskOption[] {
  return (list || []).map((x) => ({ value: x.code, text: (te && x.nameTe) || x.name }));
}

/** For a list's filter. */
export function wardFilter(o: TplOptions) {
  return { key: 'ward', label: 'Ward', options: o.wards.map((w) => ({ value: w.id, text: `Ward ${w.number}, ${w.name}` })) };
}

export const metres = (v: number | null | undefined, te = false): string => (v == null ? '' : `${Number(v.toFixed(1))}\u00a0${te ? 'మీ' : 'm'}`);
export const sqMetres = (v: number | null | undefined, te = false): string => (v == null ? '' : `${Math.round(v).toLocaleString('en-IN')} ${te ? 'చ.మీ' : 'sq m'}`);

/** How far, as a person would say it. */
export function awayText(m: number | null | undefined): string {
  return m == null ? '' : m < 1000 ? `${Math.round(m / 10) * 10} m away` : `${(m / 1000).toFixed(1)} km away`;
}

const WAITS: Record<string, PjTone> = { OFFICE: 'pending', HEAD: 'pending', FIELD: 'pending', PERSON: 'info' };

/** An application's tag: late first, then who it waits for, then how it ended. */
export function caseTag(x: { stateText: string; stateTextTe?: string; daysLate: number; waitsFor: string; state: string; documentNo?: string | null }, te = false): { tone: PjTone; text: string } {
  const text = (te && x.stateTextTe) || x.stateText;
  if (x.daysLate > 0 && x.waitsFor !== 'PERSON') return { tone: 'problem', text: te ? `${text}, ఆలస్యం` : `${text}, late` };
  if (x.waitsFor !== 'NONE') return { tone: WAITS[x.waitsFor] || 'pending', text };
  return { tone: ['REFUSED'].includes(x.state) ? 'problem' : ['WITHDRAWN', 'LAPSED', 'DROPPED'].includes(x.state) ? 'neutral' : 'done', text };
}

export const VERDICT: Record<TplVerdict, { tone: PjTone; icon: string; short: string; shortTe: string }> = {
  YES: { tone: 'done', icon: 'ri-checkbox-circle-line', short: 'Can build', shortTe: 'నిర్మించవచ్చు' },
  CONDITIONS: { tone: 'pending', icon: 'ri-error-warning-line', short: 'With conditions', shortTe: 'షరతులతో' },
  DOUBT: { tone: 'pending', icon: 'ri-question-line', short: 'Needs measuring', shortTe: 'కొలవాలి' },
  NO: { tone: 'problem', icon: 'ri-close-circle-line', short: 'Cannot build', shortTe: 'నిర్మించకూడదు' },
  UNKNOWN: { tone: 'neutral', icon: 'ri-map-pin-line', short: 'Not in the plan', shortTe: 'ప్రణాళికలో లేదు' },
};

/** What a layout is drawn in: its plots, those the city keeps for now, and the land that is not sold. */
export const PIECES: { key: string; token: string; en: string; te: string }[] = [
  { key: 'PLOT', token: '--pj-land-residential', en: 'Plots', te: 'ప్లాట్లు' }, { key: 'HELD', token: '--pj-land-commercial', en: 'Held as security', te: 'హామీగా ఉంచినవి' }, { key: 'OPEN_SPACE', token: '--pj-land-green', en: 'Open space', te: 'ఖాళీ స్థలం' },
  { key: 'AMENITY', token: '--pj-land-public', en: 'Public use', te: 'ప్రజా అవసరాలు' }, { key: 'UTILITY', token: '--pj-land-mixed', en: 'Utilities', te: 'సదుపాయాలు' }, { key: 'ROAD', token: '--pj-plan-road', en: 'Roads', te: 'రోడ్లు' },
];
export const pieceKey = (f: Pick<TplShape, 'kind' | 'held'>): string => (f.held ? 'HELD' : f.kind || 'PLOT');
export const pieceToken = (f: Pick<TplShape, 'kind' | 'held'>): string => PIECES.find((p) => p.key === pieceKey(f))?.token || '--pj-land-residential';

export const PLAN_TONE: Record<string, PjTone> = { DRAFT: 'neutral', OBJECTIONS: 'pending', APPROVED: 'info', IN_FORCE: 'done', REPLACED: 'neutral', WITHDRAWN: 'neutral' };
export const RULE_TEXT: Record<string, { text: string; tone: PjTone }> = {
  PROPOSED: { text: 'To decide', tone: 'pending' }, IN_FORCE: { text: 'In force', tone: 'done' }, COMING: { text: 'Starts later', tone: 'info' }, REPLACED: { text: 'Replaced', tone: 'neutral' }, REFUSED: { text: 'Refused', tone: 'problem' }, WITHDRAWN: { text: 'Taken back', tone: 'neutral' },
};
export const AREA_GROUP: Record<string, string> = { WATER: 'Lakes, rivers and drains', NATURE: 'Forest and nature', HERITAGE: 'Monuments and heritage', SAFETY: 'Lines, airport and safety', ADS: 'No hoardings' };
export const EFFECT_TEXT: Record<string, string> = { NO: 'No building inside the limit', NOC: 'Permission needed first', HEIGHT: 'Height is limited', NOTE: 'Allowed, with care', ADS: 'No hoardings' };
