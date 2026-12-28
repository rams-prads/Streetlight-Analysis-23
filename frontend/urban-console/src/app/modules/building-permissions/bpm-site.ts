import { PjTone } from '../../shared/ui';
import type { BpmDrawingSetup } from './bpm-drawing';

/** What the city knows of the land, the people, the site and the green side of a building, and the words for it. */

export interface BpmFact { code: string; state: 'YES' | 'ASK' | 'NO'; text: string; source: string }
export interface BpmVisit { id: string; purpose: string; ref: string | null; party: string; person: string; lat: number | null; lng: number | null; awayM: number | null; facts: any; photos: string[]; at: string }
export interface BpmStageNotice {
  id: string; stage: string; en: string; measuredSqm: number | null; licenceNo: string; signedBy: string; givenAt: string; dueAt: string; late: boolean; daysLeft: number | null; risk: string; why: string | null;
  thirdParty: string | null; thirdName: string | null; state: string; doneAt: string | null; doneBy: string | null; certificateNo: string | null;
}
export interface BpmPlanFigures { heightM: number; floors: number; cellars: number; builtUpSqm: number; groundCoverSqm: number; setbackFrontM: number; setbackRearM: number; setbackSideM: number; parkingSlots: number }
export interface BpmChange {
  changeNo: string; kind: string; kindEn?: string; state: string; wants: any; before: any; checks: { code: string; en: string; required: string; proposed: string; ok: boolean }[]; nocs: { code: string; en: string; why: string; state: string; ref?: string | null }[];
  papers: { code: string; file: string; en?: string }[]; feeLines: { en: string; amount: number; basis: string }[]; fee: number; askedAt: string; paidAt: string | null; receiptNo: string | null; dueAt: string | null; late: boolean; daysLeft: number | null;
  decidedBy: string | null; decidedAt: string | null; remark: string | null;
}
export interface BpmChangeRow extends BpmChange { appNo: string; projectName: string; permitNo: string; applicantName: string }
export interface BpmTree { species: string; girthCm: number; what: string }
export interface BpmTreeCase {
  caseNo: string; state: string; trees: BpmTree[]; reason: string | null; photos: string[]; toPlant: number; deposit: number; askedAt: string; decidedBy: string | null; decidedAt: string | null; remark: string | null; paidAt: string | null;
  leaveNo: string | null; leaveUntil: string | null; planted: { count: number; species: string; where: string; photos?: string[]; at?: string }[]; plantedAt: string | null; alive: number | null; closedAt: string | null;
}
export interface BpmTreeRow extends BpmTreeCase { appNo: string; projectName: string; address: string; applicantName: string }
export interface BpmRainPart { kind: string; count: number; acrossM: number; wideM: number | null; deepM: number; en?: string }
export interface BpmRain {
  state: string; needM3: number; rechargeM3: number; rainNo?: string; appNo?: string | null; upin?: string | null; ownerName?: string; ownerMobile?: string | null; address?: string; wardNo?: number | null; lat?: number | null; lng?: number | null;
  roofSqm?: number; holdsM3?: number; parts?: BpmRainPart[]; firstFlush?: boolean; engineerName?: string; engineerLicence?: string; askedAt?: string | null; dueAt?: string | null; late?: boolean; daysLeft?: number | null; inspectedAt?: string | null;
  inspectedBy?: string | null; awayM?: number | null; photos?: string[]; built?: BpmRainPart[]; remark?: string | null; certificateNo?: string | null; verifyCode?: string | null; seal?: string | null; issuedAt?: string | null; validTo?: string | null;
  seasonOn?: string | null; checkDue?: boolean; ranOut?: boolean; taxTold?: string | null; taxNote?: string | null; can?: { inspect: boolean; ask: boolean; season: boolean };
}
export type BpmRainRow = BpmRain & { rainNo: string; ownerName: string; address: string; holdsM3: number; roofSqm: number; parts: BpmRainPart[] };
export interface BpmWaste { needed: boolean; expectedT: number; sent: boolean; demolishSqm?: number; tonnes?: number; reusePct?: number; goesTo?: string; carrier?: string; kept?: string; at?: string }
export interface BpmUndertaking { items: { code: string; en: string }[]; signedAt: string | null; signedBy: string | null; how: string | null; seal: string | null }
export interface BpmRera { why: string; authority: string; sentAt: string | null; ack: string | null; no: string | null; on: string | null }
export interface BpmGreen { way: string; features: { code: string; en: string; dropped: boolean }[]; owed: number }
export interface BpmSite {
  newRules: boolean; visits: BpmVisit[]; stageNotices: BpmStageNotice[]; changes: BpmChange[]; trees: BpmTreeCase[]; rain: BpmRain & { needed: boolean; short: string | null }; visitBy: string | null; far: boolean; startWaits: string[];
  facts: BpmFact[]; landNo: string | null; upin?: string | null; homes: number | null; forSale?: boolean; groundWaterM3?: number | null; undertaking: BpmUndertaking | null; rera: BpmRera | null; green: BpmGreen | null; waste: BpmWaste | null;
}
/** What a person may do next about the site. Only an application's own answer carries them. */
export interface BpmSiteCan {
  sign: boolean; rain: boolean; inspectRain: boolean; waste: boolean; trees: boolean; decideTrees: boolean; plantTrees: boolean; checkTrees: boolean; rainReady: boolean; stageNotice: boolean; assign: boolean; change: string[];
  withdrawChange: string | null; decideChange: string | null; rera: boolean; dropGreen: boolean;
}
/** A value the city still has to replace with its own. */
interface Sample { isSample?: boolean }
export interface BpmSiteSetup {
  visits: Sample & { radiusM: number; siteDays: number; stageDays: number; certificateRoutes?: string[]; risk: { heightFromM: number; builtUpFromSqm: number; byLotPct: number } };
  undertakings: { code: string; en: string }[]; rera: Sample & { plotAboveSqm: number; homesAbove: number; uses: string[]; authority: string };
  changes: Sample & { days: number; reviseFlat: number; transferFlat: number; extend: { years: number; times: number; openDaysBefore: number; lateDays: number; pctOfPermitFee: number }; transferPapers: { code: string; en: string }[] };
  green: Sample & { maxRebatePct: number; maxFloorAreaPct: number; features: { code: string; en: string; rebatePct: number; floorAreaPct: number }[] };
  rain: Sample & { aboveBuiltUpSqm: number; designRainMm: number; yearRainMm: number; inspectDays: number; validYears: number; seasonFrom: string; kinds: { code: string; en: string; holds: number; round?: boolean }[] };
  trees: Sample & { plantPerFelled: number; plantPerMoved: number; depositPerFelled: number; depositPerMoved: number; leaveDays: number }; groundWater: Sample & { aboveM3Day: number };
  waste: Sample & { aboveBuiltUpSqm: number; newTonnesPerSqm: number; demolishTonnesPerSqm: number };
  drawing: BpmDrawingSetup; survey: Sample & { leastSqm: number; nearM: number } & Record<'DRONE' | 'SATELLITE' | 'GROUND', { accuracyM: number; heightAccuracyM: number }>;
}
export interface BpmVisitRow { kind: string; kindEn: string; appNo: string | null; rainNo?: string | null; name: string; address: string; wardNo: number | null; lat: number | null; lng: number | null; what: string; dueAt: string; late: boolean; daysLeft: number; setFor?: string | null; with: string | null }
export interface BpmPro { licenceNo: string; kind: string; kindEn: string; name: string; firm: string | null; mobile: string | null; validTo: string; state: string; note: string | null; changedBy: string | null }

type Word = [string, PjTone];
export const RAIN_STATE: Record<string, Word> = {
  NONE: ['Design to send', 'pending'], DESIGN: ['Design accepted', 'info'], ASKED: ['To inspect', 'pending'], FIX: ['To put right', 'problem'], CERTIFIED: ['Certified', 'done'], STOPPED: ['Not working', 'problem'],
};
export const CHANGE_STATE: Record<string, Word> = { FEE_DUE: ['Fee to pay', 'pending'], OFFICE: ['To decide', 'pending'], DONE: ['Approved', 'done'], REFUSED: ['Refused', 'problem'], WITHDRAWN: ['Taken back', 'neutral'] };
export const CHANGE_KIND: Record<string, string> = { REVISE: 'Revised plan', EXTEND: 'More time', TRANSFER: 'New owner' };
export const TREE_STATE: Record<string, Word> = {
  LISTED: ['All trees stay', 'done'], ASKED: ['To decide', 'pending'], DEPOSIT: ['Deposit to pay', 'pending'], GIVEN: ['Leave given', 'info'], REFUSED: ['Refused', 'problem'], PLANTED: ['New trees planted', 'info'], CLOSED: ['Closed', 'done'],
};
export const TREE_WHAT: Record<string, string> = { KEEP: 'Stays', FELL: 'To fell', SHIFT: 'To move' };
export const FACT_LOOK: Record<string, [string, string, string]> = { YES: ['ok', 'ri-checkbox-circle-fill', 'Confirmed'], ASK: ['', 'ri-question-line', 'To check by hand'], NO: ['no', 'ri-close-circle-fill', 'Stops the application'] };
const word = (m: Record<string, Word>) => (s: string): Word => m[s] || [s, 'neutral'];
export const rainState = (r: Pick<BpmRain, 'state' | 'ranOut' | 'checkDue'>): Word => (r.ranOut ? ['Certificate ran out', 'problem'] : r.checkDue ? ['Check before the rains', 'pending'] : word(RAIN_STATE)(r.state));
export const changeState = word(CHANGE_STATE);
export const treeState = word(TREE_STATE);

/** "2 recharge pits, 2 m by 2 m and 2.5 m deep" */
export function partText(p: BpmRainPart): string {
  const n = (p.en || p.kind).toLowerCase(), many = p.count === 1 ? n : `${n}s`;
  return `${p.count} ${many}, ${p.wideM ? `${p.acrossM} m by ${p.wideM} m` : `${p.acrossM} m across`} and ${p.deepM} m deep`;
}

export const m3 = (n: number | null | undefined) => (n == null ? '–' : `${n.toLocaleString('en-IN')} cubic metres`);

/** How far from the plot something was recorded, once it matters. */
export function awayText(m: number | null | undefined): string {
  return m == null ? '' : m >= 1000 ? `${(m / 1000).toFixed(1)} km from the plot` : `${Math.round(m)} m from the plot`;
}

const PLAN_LABEL: [keyof BpmPlanFigures, string, string][] = [
  ['heightM', 'Height', ' m'], ['floors', 'Floors', ''], ['cellars', 'Cellars', ''], ['builtUpSqm', 'Built-up area', ' sq m'], ['groundCoverSqm', 'Footprint', ' sq m'], ['setbackFrontM', 'Front setback', ' m'], ['setbackRearM', 'Rear setback', ' m'],
  ['setbackSideM', 'Side setbacks', ' m'], ['parkingSlots', 'Parking places', ''],
];

/** What a change would alter, line by line: what it was and what it becomes. */
export function changeLines(c: Pick<BpmChange, 'kind' | 'wants' | 'before'>, day: (d: string | null) => string): { label: string; was: string; now: string }[] {
  if (c.kind === 'REVISE') return PLAN_LABEL.filter(([k]) => c.wants[k] !== c.before[k]).map(([k, label, unit]) => ({ label, was: `${(c.before[k] ?? 0).toLocaleString('en-IN')}${unit}`, now: `${(c.wants[k] ?? 0).toLocaleString('en-IN')}${unit}` }));
  if (c.kind === 'EXTEND') return [{ label: 'Permit valid until', was: day(c.before.validUntil), now: day(c.wants.validUntil) }];
  return [{ label: 'Owner', was: c.before.name || '–', now: c.wants.name || '–' }, { label: 'Mobile', was: c.before.mobile || '–', now: c.wants.mobile || '–' }];
}
