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
  /** A colour token of the page's own choosing. */
  tint?: string;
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
/** A notice given on an enforcement case, and one the law still has ahead. */
export interface TplNoticeRow { noticeNo: string; code: string; title: string; text: string; days: number | null; issuedOn: string; issuedBy: string | null; servedOn: string | null; servedHow: string | null; servedHowTe: string | null; photo: string | null; answerBy: string | null; answer: string | null; answeredAt: string | null; over: boolean }
export interface TplNoticeAhead { code: string; title: string; titleTe?: string | null; days: number | null }
export interface TplGoods { goodsNo: string; caseNo: string; item: string; quantity: number; photo: string | null; keptAt: string; takenOn: string; keepUntil: string; state: 'KEPT' | 'RETURNED' | 'DISPOSED'; doneOn: string | null; note: string | null; over: boolean }

export type TplDriveResult = 'REMOVED' | 'OWNER' | 'NOT_DONE';
export interface TplDriveCase extends TplCaseRow { result: TplDriveResult | null; cost: TplMoney | null; said: string | null; usualCost: TplMoney; goods: TplGoods[] }
export interface TplDrive { driveNo: string; title: string; wardNumber: number | null; plannedOn: string; police: string | null; team: string | null; state: 'PLANNED' | 'DONE' | 'CALLED_OFF'; cases: number; cleared: number; note: string | null; photos: string[]; cost: TplMoney | null; late: boolean; list: TplDriveCase[]; can: { report: boolean; callOff: boolean } }

/** The part of one plot a road needs. */
export interface TplTaking {
  takingNo: string; workNo: string; upin: string; owner: string | null; mobile: string | null; address: string | null; plotSqm: number; areaSqm: number; givenSqm: number | null; buildingHit: boolean; geometry: ShapeGeometry; approximate: boolean; state: string; stateText: string; stateTextTe: string;
  choice: 'TDR' | 'MONEY' | null; choiceText: string | null; choiceTextTe: string | null; amount: TplMoney | null; deedNo: string | null; deedOn: string | null; tdrNo: string | null; note: string | null; noticeNo?: string | null; actions: TplAction[];
  road?: string; plannedWidthM?: number; workState?: string; objectionsUntil?: string | null; strip?: ShapeGeometry; canObject?: boolean;
}
export interface TplRoadWork {
  workNo: string; name: string; roadKey: string | null; wardNumber: number | null; widthM: number | null; plannedWidthM: number; approximate: boolean; reason: string | null; state: 'DRAFT' | 'NOTIFIED' | 'TAKING' | 'DONE' | 'DROPPED'; stateText: string; stateTextTe: string; resolutionNo: string | null; approvedOn: string | null; objectionsUntil: string | null; closedOn: string | null;
  plots: number; given: number; areaSqm: number; buildings: number; line: ShapeGeometry; strip: ShapeGeometry; today: ShapeGeometry | null; steps: TplCase['steps']; takings: TplTaking[]; objections: TplObjectionRow[]; objectionCount: { all: number; open: number }; papers: TplPaperRef[]; actions: TplAction[]; history: { text: string; textTe: string; at: string; actor?: string }[];
}
/** Development rights: extra building area earned by giving land, which may be used, sold or paid with. */
export interface TplTdr {
  tdrNo: string; holder: string; mobile: string | null; why: string; whyText: string; whyTextTe: string; fromNo: string | null; wardNumber: number | null; landSqm: number; rightsSqm: number; leftSqm: number; landValue: TplMoney | null; worth: TplMoney | null; state: 'PROPOSED' | 'ACTIVE' | 'USED' | 'STOPPED' | 'REFUSED'; stateText: string; stateTextTe: string; code: string | null; issuedOn: string | null; note: string | null; createdAt: string;
  ledger?: { kind: string; kindText: string; kindTextTe: string; sqm: number; left: number; otherNo: string | null; text: string; at: string }[]; waiting?: { appNo: string; rest: TplMoney; total: TplMoney }[]; can?: Record<'decide' | 'transfer' | 'use' | 'stop' | 'resume' | 'print', boolean>;
}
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
  notices?: TplNoticeRow[];
  noticesAhead?: TplNoticeAhead[];
  goods?: TplGoods[];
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
