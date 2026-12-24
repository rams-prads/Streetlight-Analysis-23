import type { ShapeGeometry } from '../../shared/ui/shape-map.component';

/** Module 13 (Town Planning) as its API sends it. Money comes as text and is never added up here. */
export type TplMoney = string | number;
export interface TplPage<T> { items: T[]; total: number; skip: number; limit: number; counts?: Record<string, number> }
export interface TplChoice { code: string; name: string; nameTe?: string | null }
export interface TplKind { kind: string; name: string; nameTe: string; group: TplGroup; about: string; aboutTe: string; open: boolean }
export type TplGroup = 'LAND' | 'ADVERTS' | 'ENFORCE';

export interface TplOptions {
  can: string[];
  username: string;
  collect: string[];
  wards: { id: string; number: number; name: string }[];
  kinds: TplKind[];
  adverts: { kinds: TplChoice[]; zones: TplChoice[]; apartM: number };
}

/** A piece of the plan, a road or a protected area, drawn on the planning map. */
export interface TplShape {
  id?: string;
  areaNo?: string;
  layer?: string;
  key?: string;
  name?: string | null;
  kind?: string | null;
  kindName?: string;
  group?: string;
  widthM?: number | null;
  plannedWidthM?: number | null;
  approximate?: boolean;
  limitM?: number;
  limitText?: string;
  geometry: ShapeGeometry;
  limit?: ShapeGeometry | null;
  touches?: boolean;
  problem?: boolean;
  /** A plot kept by the city until the works are done. */
  held?: boolean;
  label?: string;
  nameTe?: string;
}
export interface TplShapes { landUse: TplShape[]; roads: TplShape[]; areas: TplShape[] }

export type TplVerdict = 'YES' | 'CONDITIONS' | 'DOUBT' | 'NO' | 'UNKNOWN';
export interface TplSaid { what: string; text: string; textTe: string; source: string | null; state: 'info' | 'ok' | 'warn' | 'fail' }

/** What may be built on a plot, and why. */
export interface TplAnswer {
  on: string;
  verdict: TplVerdict;
  headline: string;
  headlineTe: string;
  approximate: boolean;
  place: { latitude: number; longitude: number; areaSqm: number | null; upin: string | null; parcelNo: string | null; surveyNo: string | null; wardNumber?: number; wardName?: string; isPoint: boolean; approximate: boolean; address?: string; doorNo?: string };
  zone: { code: string; name: string; nameTe?: string; landUse: string } | null;
  zones: { code: string; name: string; nameTe?: string; landUse: string; share: number }[];
  uses: { code: string; name: string; nameTe?: string; answer: 'YES' | 'ASK' | 'NO' }[];
  use: string | null;
  limits: { maxHeightM: number | null; heightCapM?: number; coverPercent: number | null; floorArea: number | null; gaps: { upToM: number; front: number; back: number; side: number }[] };
  road: { key: string; name: string | null; widthM: number | null; plannedWidthM: number | null; approximate: boolean; awayM: number } | null;
  takes: { key: string; road: string; deepM: number; areaSqm: number; approximate: boolean }[];
  nocs: { code: string; name: string; authority: string }[];
  conditions: TplSaid[];
  reasons: TplSaid[];
  rulesVersion: number | null;
  rulesAreSample: boolean;
  plot?: ShapeGeometry;
  shapes?: TplShapes;
}

/** A question as the server asks it; {@link askFrom} makes a form field of it. */
export interface TplField {
  key: string; label: string; labelTe?: string; kind: string; hint?: string; hintTe?: string; optional?: boolean; none?: string; missing?: string; value?: any;
  options?: { value: string; text: string; textTe?: string; help?: string }[];
  min?: number | string; max?: number | string; shape?: 'area' | 'line' | 'point'; photo?: 'needed' | 'optional'; place?: 'needed' | 'optional';
  when?: Record<string, any>;
}

export interface TplCaseRow {
  caseNo: string; kind: string; kindText: string; kindTextTe: string; group: TplGroup; state: string; stateText: string; stateTextTe: string; title: string; titleTe: string; person: string | null; firm: string | null; mobile: string | null;
  wardNumber: number | null; address: string | null; surveyNo: string | null; upin: string | null; latitude: number | null; longitude: number | null; areaSqm: number | null; source: string; sourceNo: string | null;
  waitsFor: 'OFFICE' | 'HEAD' | 'FIELD' | 'PERSON' | 'NONE'; waitsText: string; dueOn: string | null; daysLate: number; openedOn: string; closedOn: string | null; documentNo: string | null; issuedOn: string | null; validUntil: string | null;
  assignedTo: string | null; due: TplMoney; verdict: TplVerdict | null;
}

export interface TplAction { code: string; label: string; labelTe?: string; tone: 'main' | 'plain' | 'danger'; locked: string | null; intro: string | null; fields: TplField[] }
export interface TplCheckLine { state: 'ok' | 'fail' | 'warn' | 'info'; what: string; whatTe?: string; text: string; textTe?: string; source: string | null }
/** A new application of a kind: what it asks, and which answers its price and drawing are worked out from. */
export interface TplForm { kind: string; name: string; nameTe: string; about: string; aboutTe: string; preview?: string[] | null; fields: TplField[] }
export interface TplPreview { rows: { label: string; labelTe?: string; value: string; strong?: boolean }[]; problem?: string; warn?: string[]; warnTe?: string[]; marked?: TplShape[] }
/** A plot, road or open space of a layout, or a new part of a plot. */
export interface TplPiece { plotNo: string; kind: 'PLOT' | 'ROAD' | 'OPEN_SPACE' | 'AMENITY' | 'UTILITY'; kindText: string; kindTextTe: string; areaSqm: number; held: boolean; releasedOn: string | null; upin: string | null; deedNo: string | null }
export interface TplWork { code: string; name: string; nameTe?: string; freesPercent: number; state: 'WAITING' | 'TO_CHECK' | 'PASSED' | 'FAILED'; on?: string; left?: string }
export interface TplObjectionRow { objectionNo: string; person: string; text: string; state: 'OPEN' | 'ACCEPTED' | 'REJECTED'; answer: string | null; createdAt: string }
export interface TplPaperRef { ref: string; title: string }
export interface TplVisitRow {
  visitNo: string; refNo: string; purpose: string; purposeText: string; purposeTextTe: string; title: string; wardNumber: number | null; latitude: number | null; longitude: number | null; plannedOn: string; assignedTo: string | null; state: 'PLANNED' | 'DONE' | 'CALLED_OFF';
  doneBy: string | null; doneAt: string | null; awayM: number | null; photos: string[]; found: Record<string, any>; note: string | null; late: boolean; distanceM?: number | null;
}

export interface TplCase extends TplCaseRow {
  steps: { code: string; label: string; labelTe: string; done: boolean; now: boolean }[];
  about: string;
  sections: { title: string; titleTe?: string; rows: { label: string; labelTe?: string; value: any }[] }[];
  answer: TplAnswer | null;
  checkedAt: string | null;
  checks: TplCheckLine[];
  money: { lines: { component: string; text: string; textTe: string; amount: TplMoney }[]; due: TplMoney; paid: TplMoney; deposit: TplMoney; receipts: { receiptNo: string; amount: TplMoney; date: string; mode: string; status: string }[] };
  papers: TplPaperRef[];
  map: { plot: ShapeGeometry | null; point: [number, number] | null; shapes: TplShapes | null };
  visits: TplVisitRow[];
  decisionNote: string | null;
  ask: string | null;
  hasPaper: boolean;
  marked?: TplShape[];
  plots?: TplPiece[];
  works?: TplWork[];
  notice?: { on: string; until: string; text: string; open: boolean };
  objections?: TplObjectionRow[];
  actions: TplAction[];
  history: { text: string; textTe: string; at: string; actor?: string }[];
  [more: string]: any;
}

export interface TplDue { refNo: string; kindText: string; kindTextTe: string; title: string; titleTe: string; name: string; due: TplMoney; parts: { component: string; text: string; textTe: string; amount: TplMoney }[]; payable: boolean }
export interface TplCounterItem { refNo: string; kindText: string; title: string; name: string; where: string; due: TplMoney; wardNumber: number | null; payBy: string | null }

export interface TplPlanChoices { landUses: (TplChoice & { zone: string })[]; owners: TplChoice[]; wards: any[]; layers: any[] }
export interface TplPlan {
  planNo: string; name: string; nameTe: string | null; kind: 'MASTER' | 'CHANGE'; state: string; stateText: string; preparedBy: string | null; source: string | null; about: string | null; aboutTe: string | null; caseNo: string | null;
  publishedOn: string | null; objectionsUntil: string | null; openNow: boolean; resolutionNo: string | null; resolutionOn: string | null; notificationNo: string | null; approvedBy: string | null; approvedAt: string | null; effectiveFrom: string | null; endNote: string | null;
  createdBy: string; createdAt: string; objections: { all: number; open: number }; pieces: number | null;
  features: (TplShape & { takesAway: boolean; change: string; changeTe: string; note: string | null })[]; papers: TplPaperRef[]; history: { text: string; at: string; actor?: string }[]; can: { edit: boolean; publish: boolean; approve: boolean; withdraw: boolean };
}
