import { dateText, plural } from '../../shared/format/pj-format';
import { PjTone } from '../../shared/ui';

/** Buildings once they stand (FNC-N05 to N09, N11, N15, N16): what the server sends about them, and the words and colours for it. */

export interface FncFinding {
  id: string; buildingNo: string | null; appNo: string | null; source: string; sourceNo: string | null; code: string; en: string; note: string | null; photo: string | null; foundOn: string; dueOn: string;
  state: 'OPEN' | 'FIXED' | 'CLOSED'; late: boolean; daysLeft: number; fixedNote: string | null; fixedPapers: string[]; fixedBy: string | null; fixedAt: string | null; closedBy: string | null; closedAt: string | null;
  name?: string; address?: string; grade?: string;
}
export interface FncQuery { id: string; question: string; askedBy: string; askedAt: string; answer: string | null; papers: string[]; answeredBy: string | null; answeredAt: string | null }
export interface FncFound { code: string; en: string; ok: boolean | null; note: string | null; reading: number | null; unit: string | null; photo: string | null }
export interface FncVisit {
  visitNo: string; buildingNo: string | null; appNo: string | null; fireNo: string | null; purpose: string; state: string; why: string | null; dueOn: string; setFor: string | null; person: string | null; at: string | null;
  awayM: number | null; far: boolean; photos: string[]; remark: string | null; decidedBy: string | null; decidedAt: string | null; decisionNote: string | null; found: FncFound[]; missing: number;
}
export interface FncVisitRow extends FncVisit {
  name: string; part: string | null; address: string; wardNo: number | null; grade: string; latitude: number | null; longitude: number | null; ownerName: string | null; ownerMobile: string | null; purposeEn: string; late: boolean; daysLeft: number;
  can: { report: boolean; decide: boolean; cancel: boolean }; needsAnother: boolean; items?: import('./fnc-utils').FncCheck[];
}
export interface FncAudit {
  auditNo: string; buildingNo: string; licenceNo: string; auditor: string; why: string | null; state: 'ASKED' | 'REPORTED' | 'RETURNED' | 'ACCEPTED' | 'CANCELLED'; askedAt: string; dueOn: string; late: boolean; daysLeft: number | null; visitedOn: string | null;
  found: { code: string; en: string; note: string | null }[]; photos: string[]; summary: string | null; decidedBy: string | null; decidedAt: string | null; decisionNote: string | null; name?: string; address?: string; grade?: string;
}
export interface FncAuditor { licenceNo: string; name: string; person: string; mobile: string | null; validTo: string; state: string; note: string | null; ended: boolean; usable: boolean }
export interface FncNotice {
  noticeNo: string; code: string; en: string; text: string; checkCode: string; servedHow: string; servedEn: string; servedOn: string; until: string; over: boolean; photo: string | null; givenBy: string; answer: string | null; answerPapers: string[]; answeredAt: string | null;
}
export interface FncCut { code: string; en: string; to: string; letterNo: string; sentOn: string; doneOn: string | null; restoredOn: string | null }
export interface FncCase {
  caseNo: string; buildingNo: string; name: string; address: string; wardNo: number | null; grade: string; latitude: number | null; longitude: number | null; ownerName: string | null; ownerMobile: string | null; ground: string; groundEn: string; text: string;
  danger: boolean; state: 'NOTICE' | 'ORDERED' | 'SEALED' | 'CLOSED'; openedBy: string; openedAt: string; orderNo: string | null; orderText: string | null; orderedBy: string | null; orderedAt: string | null; sealedAt: string | null; sealedBy: string | null;
  sealPhoto: string | null; publicFrom: string | null; cuts: FncCut[]; court: { court: string; caseNo: string; filedOn: string; nextOn: string | null; outcome: string | null } | null; closedBy: string | null; closedAt: string | null; closedText: string | null;
  notices: FncNotice[]; next: { code: string | null; en: string; days?: number; says?: string; locked: boolean; opensOn?: string; why: string | null }; openFindings: number; days: number; needsChief: boolean;
  can: { notice: boolean; order: boolean; seal: boolean; cut: boolean; court: boolean; publish: boolean; close: boolean; answer: boolean };
}
export interface FncFire {
  fireNo: string; buildingNo: string | null; name: string | null; grade: string | null; upin: string | null; place: string; wardNo: number | null; latitude: number | null; longitude: number | null; nocThen: string | null; nocThenEn: string | null; at: string;
  reachedAt: string | null; outAt: string | null; minutesToReach: number | null; station: string | null; engines: number; cause: string; causeEn: string; text: string; hurt: number; died: number; loss: number | null; photos: string[]; state: 'REVIEW' | 'DONE' | string;
  reviewDue: string | null; reviewLate: boolean; reviewText: string | null; reviewedBy: string | null; reviewedAt: string | null; visitNo: string | null; visitState: string | null;
}
export interface FncBuildingRow {
  buildingNo: string; name: string; part: string | null; address: string; wardNo: number | null; latitude: number | null; longitude: number | null; upin: string | null; licenceNo: string | null; occupancy: string; occupancyEn: string; heightM: number; floors: number;
  builtUpSqm: number; occupants: number; beds: number | null; hazardous: string | null; ownerName: string | null; ownerMobile: string | null; score: number; baseScore: number; grade: string; reasons: { text: string; points: number }[]; state: string; noc: string;
  appNo: string | null; certificateNo: string | null; validUntil: string | null; expiresInDays: number | null; openFindings: number; fixedFindings: number; lateFindings: number; visitedOn: string | null; visitDue: string | null; visitLate: boolean;
  auditedOn: string | null; auditDue: string | null; auditLate: boolean; roadName: string | null; roadWidthM: number | null; roadApprox: boolean; caseNo: string | null;
}
export interface FncBuilding extends FncBuildingRow {
  findings: FncFinding[]; visits: FncVisit[]; audits: FncAudit[]; cases: FncCase[]; fires: FncFire[]; history: { kind: string; text: string; by: string; at: string }[]; renewedBy: string | null;
  can: { renew: boolean; visit: boolean; audit: boolean; case: boolean; gone: boolean };
}
export interface FncTrade {
  licenceNo: string; name: string; ownerName: string | null; ownerMobile: string | null; category: string; address: string; upin: string | null; areaSqm: number | null; units: number; state: 'NONE' | 'UNKNOWN' | 'ENDED' | 'VALID'; number: string | null;
  validUntil: string | null; buildingNo: string | null; occupancy: string | null;
}
export interface FncStation { id: string; name: string; address: string | null; phone: string | null; lat: number; lng: number; engines: number; open: boolean }
export interface FncHydrant {
  id: string; name: string; lat: number; lng: number; status: string; note: string | null; checkedOn: string | null; pressureZone: string | null; sizeMm: number | null; source: string; bar: number | null; testedAt: string | null; testedBy: string | null; testNote: string | null;
  state: 'BROKEN' | 'WEAK' | 'UNTESTED' | 'GOOD';
}

type Words = Record<string, { text: string; tone: PjTone }>;
export const NOC: Words = {
  VALID: { text: 'NOC in force', tone: 'done' }, ENDED: { text: 'NOC ended', tone: 'problem' }, WITHDRAWN: { text: 'NOC taken back', tone: 'problem' }, ASKED: { text: 'Applied', tone: 'info' }, NONE: { text: 'No NOC', tone: 'problem' },
  NOT_NEEDED: { text: 'NOC not needed', tone: 'neutral' },
};
const CASE: Words = { NOTICE: { text: 'Notice stage', tone: 'pending' }, ORDERED: { text: 'Closure ordered', tone: 'problem' }, SEALED: { text: 'Sealed', tone: 'problem' }, CLOSED: { text: 'Closed', tone: 'done' } };
const VISIT: Words = {
  DUE: { text: 'To be made', tone: 'neutral' }, RETURNED: { text: 'Sent back', tone: 'pending' }, REPORTED: { text: 'To be checked', tone: 'info' }, ACCEPTED: { text: 'Accepted', tone: 'done' }, CANCELLED: { text: 'Called off', tone: 'neutral' },
};
const AUDIT: Words = {
  ASKED: { text: 'Waiting for the report', tone: 'neutral' }, RETURNED: { text: 'Sent back', tone: 'pending' }, REPORTED: { text: 'To be checked', tone: 'info' }, ACCEPTED: { text: 'Accepted', tone: 'done' }, CANCELLED: { text: 'Called off', tone: 'neutral' },
};
export const WATER: Words = { GOOD: { text: 'Good pressure', tone: 'done' }, WEAK: { text: 'Weak', tone: 'problem' }, BROKEN: { text: 'Not working', tone: 'problem' }, UNTESTED: { text: 'Not tested', tone: 'neutral' } };
export const TRADE: Words = { NONE: { text: 'No NOC', tone: 'problem' }, UNKNOWN: { text: 'Not found', tone: 'pending' }, ENDED: { text: 'NOC ended', tone: 'problem' }, VALID: { text: 'NOC in force', tone: 'done' } };
const FOUND_BY: Record<string, string> = { APPLICATION: 'the NOC inspection', VISIT: 'an inspection', AUDIT: 'an audit' };
export const foundBy = (source: string) => FOUND_BY[source] || 'an inspection';
const other = (code: string) => ({ text: code, tone: 'neutral' as PjTone });

export const nocTag = (code: string) => NOC[code] || other(code);
export const caseTag = (c: { state: string }) => CASE[c.state] || other(c.state);

/** "5 days late", "Due today", "Due 12 Jan 2027". */
export function dueText(day: string, daysLeft: number): string {
  return daysLeft < 0 ? `${plural(-daysLeft, 'day')} late` : daysLeft === 0 ? 'Due today' : `Due ${dateText(day)}`;
}

/** One building in a word: what is worst about it comes first. */
export function buildingTag(b: Pick<FncBuildingRow, 'state' | 'noc'>): { text: string; tone: PjTone } {
  if (b.state === 'SEALED') return { text: 'Sealed', tone: 'problem' };
  if (b.state === 'UNSAFE') return { text: 'Action taken', tone: 'problem' };
  if (b.state === 'GONE') return { text: 'Off the register', tone: 'neutral' };
  return nocTag(b.noc);
}

export function visitTag(v: Pick<FncVisitRow, 'state' | 'dueOn'> & { late?: boolean; daysLeft?: number }): { text: string; tone: PjTone } {
  return v.state === 'DUE' && v.daysLeft != null ? { text: dueText(v.dueOn, v.daysLeft), tone: v.late ? 'problem' : v.daysLeft <= 1 ? 'pending' : 'neutral' } : VISIT[v.state] || other(v.state);
}

export function auditTag(a: Pick<FncAudit, 'state' | 'dueOn' | 'late' | 'daysLeft'>): { text: string; tone: PjTone } {
  return a.late ? { text: dueText(a.dueOn, a.daysLeft!), tone: 'problem' } : AUDIT[a.state] || other(a.state);
}

export function findingTag(f: Pick<FncFinding, 'state' | 'late' | 'dueOn' | 'daysLeft'>): { text: string; tone: PjTone } {
  if (f.state === 'CLOSED') return { text: 'Put right', tone: 'done' };
  if (f.state === 'FIXED') return { text: 'Said to be put right', tone: 'info' };
  return { text: f.daysLeft >= 0 && !f.late ? `Fix by ${dateText(f.dueOn)}` : dueText(f.dueOn, f.daysLeft), tone: f.late ? 'problem' : 'pending' };
}

export function noticeTag(n: Pick<FncNotice, 'over' | 'until' | 'answer'>): { text: string; tone: PjTone } {
  return n.answer ? { text: 'Answered', tone: 'info' } : n.over ? { text: `Ran out ${dateText(n.until)}`, tone: 'neutral' } : { text: `Runs until ${dateText(n.until)}`, tone: 'pending' };
}

/** "1.4 km" or "320 m". */
export function farText(m: number | null | undefined): string {
  return m == null ? '–' : m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${Math.round(m)} m`;
}

/** Where a building's own visits, notices and papers are worked on. */
export const buildingPage = (no: string) => `building/${no}`;

export interface BuildingNext { tone: PjTone; icon: string; title: string; text: string }

/** The one thing about a building that comes before the rest, for its owner or for the fire cell. */
export function buildingNext(b: FncBuilding, owner = false): BuildingNext {
  const c = b.cases.find((x) => x.state !== 'CLOSED');
  if (c?.state === 'SEALED') return { tone: 'problem', icon: 'ri-lock-line', title: 'Closed and sealed', text: owner ? 'Nobody may use the building. Put right what the order names, then write to the fire cell.' : `Sealed on ${dateText(c.sealedAt)}. Close the case when it is safe again.` };
  if (c?.state === 'ORDERED') return { tone: 'problem', icon: 'ri-alarm-warning-line', title: 'Ordered to close', text: owner ? 'Empty the building. The fire cell comes to seal it.' : `Order ${c.orderNo} is given. The building has to be sealed.` };
  if (c?.can.answer) return { tone: 'problem', icon: 'ri-mail-line', title: `Answer the ${c.notices[c.notices.length - 1].en.toLowerCase()}`, text: `It runs until ${dateText(c.notices[c.notices.length - 1].until)}.` };
  if (c?.danger && !owner) return { tone: 'problem', icon: 'ri-alarm-warning-line', title: 'People are in danger', text: c.can.order ? 'You can order it closed at once, without waiting for the notices.' : 'The Commissioner can order it closed at once, without waiting for the notices.' };
  if (c && !owner) return { tone: 'pending', icon: 'ri-mail-send-line', title: c.next.locked ? 'A notice is running' : `Next: ${c.next.en.toLowerCase()}`, text: c.next.locked ? `${c.next.why}. The next step opens on ${dateText(c.next.opensOn!)}.` : c.needsChief ? 'The Commissioner gives the order.' : c.notices.length ? 'The notice before it has run out.' : 'No notice is given yet.' };
  if (b.lateFindings) return { tone: 'problem', icon: 'ri-tools-line', title: `${plural(b.lateFindings, 'safety measure')} late`, text: owner ? 'Put them right and send photos now, or a notice follows.' : 'The last day has passed. A notice can be given.' };
  const said = b.fixedFindings || 0, left = b.openFindings - said;
  if (left > 0) return { tone: 'pending', icon: 'ri-tools-line', title: `${plural(left, 'safety measure')} to put right`, text: (owner ? 'Send a photo of each when it is done.' : 'The owner has been told, and the days are running.') + (said ? ` ${said} more ${said === 1 ? 'waits' : 'wait'} for the fire cell to look again.` : '') };
  if (said) return { tone: owner ? 'info' : 'pending', icon: 'ri-search-eye-line', title: owner ? 'The fire cell looks again' : `${plural(said, 'measure')} said to be put right`, text: owner ? 'You said every measure is put right. An officer checks it on the next visit.' : 'Look again on the next visit, then it is closed.' };
  if (b.noc === 'ENDED' || b.noc === 'WITHDRAWN') return { tone: 'problem', icon: 'ri-award-line', title: b.noc === 'ENDED' ? 'The Fire NOC has ended' : 'The Fire NOC is taken back', text: b.renewedBy ? `Renewal ${b.renewedBy} is on its way.` : 'It has to be renewed before the building is used.' };
  if (b.noc === 'NONE') return { tone: 'problem', icon: 'ri-award-line', title: 'No Fire NOC', text: owner ? 'This building needs one. Apply for it now.' : 'This building needs one and has not asked for it.' };
  if (b.renewedBy) return { tone: 'info', icon: 'ri-refresh-line', title: 'Renewal on its way', text: `Application ${b.renewedBy}. The old NOC stays in force until its last day.` };
  if (b.can.renew) return { tone: 'pending', icon: 'ri-alarm-line', title: 'Renew the Fire NOC', text: `It ends on ${dateText(b.validUntil)}.` };
  if (!owner && b.visitLate) return { tone: 'pending', icon: 'ri-map-pin-user-line', title: 'A visit is late', text: `It was due on ${dateText(b.visitDue)}.` };
  if (b.auditLate) return { tone: 'pending', icon: 'ri-file-search-line', title: 'A fire audit is due', text: owner ? 'The fire cell names an auditor, and you pay for it.' : `It was due on ${dateText(b.auditDue)}.` };
  if (b.noc === 'ASKED') return { tone: 'info', icon: 'ri-time-line', title: 'Fire NOC applied for', text: `Application ${b.appNo} is being decided.` };
  return { tone: 'done', icon: 'ri-shield-check-line', title: 'Nothing is waiting', text: b.visitDue ? `The next visit is due by ${dateText(b.visitDue)}.` : 'Every measure on record is in place.' };
}
