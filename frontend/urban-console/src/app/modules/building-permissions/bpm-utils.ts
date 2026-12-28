import { PjTone } from '../../shared/ui';

export { rupees, rupeesShort, dayText, dateTimeText, errorText, tokenColour } from '../fire-noc/fnc-utils';
import { dayText, dateTimeText, rupees } from '../fire-noc/fnc-utils';
import { FeeMoney } from '../../shared/fee-desk/fee-utils';
import type { Ask } from '../../shared/register';
import type { BpmDrawing } from './bpm-drawing';
import { BpmSite, BpmSiteCan, BpmSiteSetup } from './bpm-site';

/** What the forms of an application are built with: its address, an empty answer as nothing, and today by the person's clock. */
export const at = (a: { appNo: string }, step: string) => `/applications/${encodeURIComponent(a.appNo)}/${step}`;
export const blank = (s: any) => (typeof s === 'string' ? s.trim() || null : s ?? null);
export const today = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);

/** A button for a step: a form, the completion notice, or the signing of the undertakings. `first` ones come before the older steps. */
export interface BpmStepButton { text: string; icon: string; main: boolean; ask?: () => Ask; complete?: boolean; sign?: boolean; first?: boolean }

export interface BpmRule { code: string; en: string; required: string; proposed: string; ok: boolean }
/** A question to one department: when it was asked, by when it should answer, and what it said. */
export interface BpmNocAsk {
  id: string; authority: string; askedAt: string; dueAt: string; late: boolean; daysLeft: number | null; reminders: number; answeredAt: string | null; remark: string | null;
  linkNo: string | null; state: string; ref: string | null;
}
export interface BpmNoc extends Partial<Omit<BpmNocAsk, 'ref'>> { code: string; en: string; why: string; ref: string | null; at: string | null }
/** One line of the list of questions to departments. */
export interface BpmNocRow extends BpmNocAsk { appNo: string; name: string; code: string; phase: string; projectName: string; wardNo: number | null }
export interface BpmShortfall { items: { text: string; answer?: string; files?: string[] }[]; raisedBy: string; raisedAt: string; replyBy: string; repliedAt: string | null; state: string; late: boolean }
export interface BpmAppeal { appealNo: string; against: string; grounds: string; papers: string[]; filedAt: string; dueAt: string; state: string; decision: string | null; decidedBy: string | null; decidedAt: string | null }
export interface BpmMortgage {
  state: string; pct: number; neededSqm: number; areaSqm?: number; where?: string; deedNo?: string; deedDate?: string; office?: string; paper?: string | null; givenBy?: string; checkedBy?: string | null;
  remark?: string | null; releasedAt?: string | null; releaseNo?: string | null;
}
export interface BpmUnit { floorNo: number; name: string; use: string; useEn?: string; areaSqm: number }
export interface BpmDeviation { code: string; en: string; approved: number; measured: number; pct: number; state: string; charge: number }
/** A finished building, or a finished part of it, on its way to an occupancy certificate. */
export interface BpmCompletion {
  id: string; kind: string; partName: string | null; units: BpmUnit[]; papers: { code: string; en: string; by: string; ref: string; file: string | null }[]; declaredSqm: number; heightM: number; noticeAt: string; dueAt: string;
  daysLeft: number | null; state: string; inspectedAt: string | null; inspectedBy: string | null; measured: any; checks: BpmCheck[]; photos: string[]; deviations: BpmDeviation[]; charge: number; remark: string | null;
  conditions: string | null; planningCase: string | null; certificateNo: string | null; verifyCode: string | null; issuedAt: string | null; issuedBy: string | null; fire: BpmNocAsk | null;
}
export interface BpmCompletionRow extends BpmCompletion { appNo: string; projectName: string; address: string; wardNo: number | null; applicantName: string; waits: string[] }
export interface BpmObjection { objectionNo: string; appNo: string; projectName: string; permitNo: string; permitStatus: string; name: string; mobile: string; text: string; filedAt: string; state: string; answer: string | null; answeredBy: string | null; answeredAt: string | null }
export interface BpmFeeLine { en: string; amount: number; basis: string }
export interface BpmCheck { code: string; en: string; ok?: boolean | null }
export interface BpmStage { stage: string; en: string; at: string; by: string; approvedSqm: number; measuredSqm: number; deviationPct: number; ok: boolean; remark: string | null; penalty: number;
  /** Every measure, where more than the area was taken. `beyond`: too much for a charge, so Town Planning has it. */
  rows?: BpmDeviation[]; beyond?: boolean; caseNo?: string | null }
export interface BpmEvent { at: string; by: string; action: string; remark: string }
/** What Town Planning's map says of the place, and what an officer has to confirm there. */
export interface BpmPlanning { verdict: string; headline: string; approximate: boolean; doubts: string[] }
export interface BpmApplication {
  planning?: BpmPlanning | null;
  site?: BpmSite;
  drawings?: BpmDrawing[];
  /** What must be left open on this plot, in words. */
  keepFree?: string[];
  id: string; appNo: string; route: string; projectName: string; address: string; wardNo: number | null; surveyNo: string | null;
  lat: number | null; lng: number | null; zone: string; zoneEn: string; use: string; useEn: string; plotSqm: number; roadWidthM: number;
  nearWaterBody: boolean; heightM: number; floors: number; cellars: number; builtUpSqm: number; groundCoverSqm: number;
  setbackFrontM: number; setbackRearM: number; setbackSideM: number; parkingSlots: number;
  applicantName: string; applicantMobile: string | null; architectName: string | null; architectLicence: string | null; channel: string;
  scrutiny: BpmRule[]; scrutinyOk: boolean; nocs: BpmNoc[]; nocsPending: number; fee: number; feeLines: BpmFeeLine[];
  feePaidAt: string | null; feeRef: string | null; status: string; inspectionAt: string | null; inspectorName: string | null;
  inspectedAt: string | null; inspectionRemark: string | null; checklist: BpmCheck[]; decisionRemark: string | null;
  permitNo: string | null; verifyCode: string | null; approvedAt: string | null; approvedByName: string | null; validUntil: string | null;
  commencedAt: string | null; stages: BpmStage[]; nextStage: { code: string; en: string; measures: string } | null;
  penalty: number; penaltyPaidAt: string | null; ocNo: string | null; ocIssuedAt: string | null; events: BpmEvent[]; createdAt: string;
  penaltyDue: number; seal: string | null; nocsLate: number; paused: boolean; daysPaused: number; waits: string[];
  objectionsUntil: string | null; objections: number; objectionsOpen: number;
  shortfall: BpmShortfall | null; appeal: BpmAppeal | null; appealBy?: string | null; mortgage: BpmMortgage | null; completions: BpmCompletion[]; money?: FeeMoney;
  daysOpen: number | null; deemed: boolean; deemedRevokeBy: string | null; decisionDue: string | null; daysLeft: number | null;
  postCheckedAt: string | null; postCheckBy: string | null; postCheckDue: boolean;
  can?: { pay: boolean; schedule: boolean; inspect: boolean; noc: boolean; approve: boolean; reject: boolean; commence: boolean; stage: boolean; oc: boolean; revoke: boolean; postcheck: boolean;
    ask: boolean; reply: boolean; mortgage: boolean; checkMortgage: boolean; complete: string[]; inspectFinished: boolean; appeal: boolean; accept: boolean; decideAppeal: boolean } & Partial<BpmSiteCan>;
}
/** One rule the module applies, and whether it is official, only reported in the press, or a sample the city must replace. */
export interface BpmSource { code: string; en: string; value: string; status: 'official' | 'reported' | 'sample'; source: string; url: string }
export interface BpmSetup extends BpmSiteSetup {
  zones: { code: string; en: string; uses: string[] }[]; uses: { code: string; en: string; parkingPer100Sqm: number }[];
  routes: any; rules: any; nocs: any[]; fees: any; deviation: any; checklist: BpmCheck[]; stages: any[]; validityYears: number; staff: boolean; field?: boolean; cashier: boolean; chief: boolean;
  shortfall: { askWithinDays: number; replyDays: number }; objections: { days: number }; appeal: { withinDays: number; decideDays: number; to: string };
  completion: { days: number; papers: { code: string; en: string; file?: boolean; fromHeightM?: number }[]; checks: { code: string; en: string }[] };
  sources: BpmSource[];
}

const STATUS: { [s: string]: [string, PjTone] } = {
  FEE_DUE: ['Fee to pay', 'pending'], SCRUTINY: ['Scrutiny', 'info'], INSPECTION: ['Site inspection', 'info'],
  APPROVED: ['Permit issued', 'done'], CONSTRUCTION: ['Under construction', 'info'], OC_ISSUED: ['Occupancy certificate', 'done'],
  REJECTED: ['Rejected', 'neutral'], REVOKED: ['Revoked', 'problem'],
};
export const STATUSES = Object.keys(STATUS);
export function statusText(s: string): string {
  return STATUS[s]?.[0] || s;
}
export function statusTone(a: Pick<BpmApplication, 'status' | 'penaltyDue'>): PjTone {
  if (a.status === 'CONSTRUCTION' && a.penaltyDue > 0) return 'problem';
  return STATUS[a.status]?.[1] || 'neutral';
}

const ROUTE: { [r: string]: [string, string, string] } = {
  EXEMPT: ['Registration only', 'ri-file-list-line', 'Small plot, up to 7 m'],
  INSTANT: ['Instant approval', 'ri-flashlight-line', 'Self-certified, up to 10 m'],
  SINGLE_WINDOW: ['Single window', 'ri-government-line', 'Scrutiny and site inspection'],
};
export const ROUTES = Object.keys(ROUTE);
export function routeText(r: string): string {
  return ROUTE[r]?.[0] || r;
}
export function routeIcon(r: string): string {
  return ROUTE[r]?.[1] || 'ri-file-line';
}
export function routeSub(r: string): string {
  return ROUTE[r]?.[2] || '';
}
/** The colour token each route is drawn in. */
export const ROUTE_VAR: { [r: string]: string } = { EXEMPT: '--pj-done-ink', INSTANT: '--pj-saffron', SINGLE_WINDOW: '--pj-svc-bpm' };

const ACTIONS: { [a: string]: string } = {
  RECEIVED: 'Application received', FEE_PAID: 'Fee paid', INSPECTION_SET: 'Site inspection set', INSPECTED: 'Site inspected',
  NOC_RECEIVED: 'NOC received', APPROVED: 'Permit issued', REJECTED: 'Rejected', COMMENCED: 'Work started',
  STAGE_CHECKED: 'Stage inspected', PENALTY_PAID: 'Penalty paid', OC_ISSUED: 'Occupancy certificate issued', REVOKED: 'Permit revoked',
  PLAN_CHANGED: 'The city\'s plan changed', TO_CONFIRM: 'To confirm on site',
  DEEMED_APPROVED: 'Approved by law (21 days)', POST_CHECKED: 'Self-certification verified',
  NOCS_ASKED: 'Departments asked', NOC_REFUSED: 'NOC refused', NOC_DEEMED: 'NOC taken as given', NOC_REMINDED: 'Department reminded',
  SHORTFALL: 'Missing things asked for', SHORTFALL_REPLIED: 'Applicant replied', APPEALED: 'Appeal filed', APPEAL_ALLOWED: 'Appeal allowed', APPEAL_DISMISSED: 'Appeal dismissed',
  DECISION_ACCEPTED: 'Decision accepted', SENT_TO_PLANNING: 'Sent to Town Planning', REFUND_ASKED: 'Refund asked for', OBJECTION: 'Objection from the public', OBJECTION_ANSWERED: 'Objection answered',
  MORTGAGE: 'Mortgage deed given', MORTGAGE_CHECKED: 'Mortgage deed checked', MORTGAGE_RELEASED: 'Mortgage released', COMPLETION_NOTICE: 'Building finished', FINISHED_CHECKED: 'Finished building inspected',
  PART_OC_ISSUED: 'Part certificate issued',
  SIGNED: 'Undertakings signed', STAGE_NOTICE: 'Stage reached', STAGE_GIVEN: 'Inspection given out', CHANGE_ASKED: 'Change asked for', CHANGE_PAID: 'Fee for the change paid', CHANGE_WITHDRAWN: 'Change taken back', CHANGED: 'Permit changed', CHANGE_REFUSED: 'Change refused',
  RAIN_DESIGN: 'Rainwater design sent', RAIN_READY: 'Rainwater structure ready', RAIN_CHECKED: 'Rainwater structure inspected', RAIN_CERTIFIED: 'Rainwater structure certified', TREES_LISTED: 'Trees listed', TREES_DECIDED: 'Leave for the trees decided', TREES_REFUSED: 'Leave for the trees refused',
  TREES_PAID: 'Tree deposit paid', TREES_PLANTED: 'New trees planted', TREES_CHECKED: 'Trees checked', WASTE_PLAN: 'Building waste plan sent', WASTE_SENT: 'Waste plan passed on', RERA_SENT: 'Permit shared with RERA', RERA_REGISTERED: 'Registered with RERA',
  DRAWING_READ: 'Drawing measured', GREEN_PROMISED: 'Green features promised', GREEN_DROPPED: 'Green feature not built', GREEN_PAID: 'Rebate paid back',
};
export function actionText(a: string): string {
  return ACTIONS[a] || a;
}

/** How long the town planning section has left before a single-window application is approved by law. */
function leftText(a: BpmApplication): string {
  if (a.daysLeft == null) return '';
  return a.daysLeft <= 0 ? 'The 21 days are up: it will be approved by law.' : `${a.daysLeft} ${a.daysLeft === 1 ? 'day' : 'days'} left before it is approved by law.`;
}

export function sqm(n: number | null | undefined): string {
  return n == null ? '–' : Math.round(n).toLocaleString('en-IN') + ' sq m';
}

export interface BpmStep { label: string; icon: string; state: 'done' | 'now' | 'todo' | 'stop' }
export interface BpmNext { tone: string; icon: string; title: string; text: string }

/** The stages of an application from fee to occupancy certificate, each done, current, still to come or where it stopped. */
export function bpmTrack(a: BpmApplication): BpmStep[] {
  const sw = a.route === 'SINGLE_WINDOW';
  const steps = [
    { key: 'FEE', label: 'Fee', icon: 'ri-money-rupee-circle-line' },
    ...(sw ? [{ key: 'SCRUTINY', label: 'Scrutiny', icon: 'ri-file-search-line' }, { key: 'SITE', label: 'Site visit', icon: 'ri-map-pin-user-line' }] : []),
    { key: 'PERMIT', label: 'Permit', icon: 'ri-file-shield-2-line' },
    { key: 'BUILD', label: 'Building', icon: 'ri-hammer-line' },
    { key: 'OC', label: 'Occupancy', icon: 'ri-home-smile-line' },
  ];
  const reached = (): number => {
    if (a.status === 'OC_ISSUED') return steps.length;
    if (a.status === 'CONSTRUCTION') return steps.length - 2;
    if (a.status === 'APPROVED') return steps.length - 3;
    if (a.status === 'INSPECTION') return 2;
    if (a.status === 'SCRUTINY') return 1;
    return 0;
  };
  if (a.status === 'REJECTED' || a.status === 'REVOKED') {
    const at = a.status === 'REVOKED' ? steps.findIndex((s) => s.key === 'PERMIT') : a.inspectedAt ? 2 : a.feePaidAt ? 1 : 0;
    return steps.map((s, i) => ({ label: s.label, icon: s.icon, state: i < at ? 'done' : i === at ? 'stop' : 'todo' }));
  }
  const at = reached();
  return steps.map((s, i) => ({ label: s.label, icon: s.icon, state: i < at ? 'done' : i === at ? 'now' : 'todo' }));
}

/** The finished building, or part of it, that waits for its certificate. */
export function openNotice(a: BpmApplication): BpmCompletion | null {
  return a.completions.find((c) => c.state !== 'ISSUED') || null;
}

const plural = (n: number, one: string, many = one + 's') => `${n} ${n === 1 ? one : many}`;

function shortfallNext(a: BpmApplication, f: BpmShortfall, citizen: boolean): BpmNext {
  const by = dayText(f.replyBy), n = plural(f.items.length, 'thing');
  return citizen
    ? { tone: 'problem', icon: 'ri-mail-unread-line', title: `${n} missing: reply by ${by}`, text: 'Answer everything in one go. Your 21 days stand still until you do.' }
    : { tone: f.late ? 'problem' : 'pending', icon: 'ri-pause-circle-line', title: f.late ? `No reply since ${by}` : `Waiting for the applicant until ${by}`,
        text: `${n} asked for. The 21 days stand still: ${plural(Math.max(0, a.daysLeft ?? 0), 'day')} will be left.` };
}

/** Where the code on a permit or a certificate leads: the page anyone can open to check it. */
export function checkLink(city: string, code: string): string {
  return `${location.origin}/public/building-permits?tenant=${encodeURIComponent(city)}&page=check&code=${encodeURIComponent(code)}`;
}

/** What can be paid now, all together: the first fee, or later a charge, a change to the permit, a deposit for trees and a rebate to give back. */
export function toPay(a: BpmApplication): { amount: number; what: string } {
  if (a.status === 'FEE_DUE') return { amount: a.fee, what: 'the permit fee' };
  const s = a.site, parts: [number, string][] = [
    [Number(a.penaltyDue || 0), 'the charge for building more than the plan'], ...(s?.changes || []).filter((c) => c.state === 'FEE_DUE').map((c): [number, string] => [Number(c.fee), 'the change to the permit']),
    ...(s?.trees || []).filter((t) => t.state === 'DEPOSIT').map((t): [number, string] => [Number(t.deposit), 'the deposit for the trees']), [Number(s?.green?.owed || 0), 'the green rebate to pay back'],
  ];
  const due = parts.filter(([n]) => n > 0);
  return { amount: due.reduce((n, [x]) => n + x, 0), what: andList(due.map(([, w]) => w)) };
}

/** What is still wanted for the site before the permit, or before work starts, in the owner's words or the office's. */
function siteWaits(a: BpmApplication): string[] {
  const s = a.site;
  if (!s?.newRules) return [];
  const out = s.undertaking && !s.undertaking.signedAt ? ['the undertakings have to be signed'] : [];
  if (s.rain.short) out.push(s.rain.state === 'NONE' ? 'the rainwater design has to be sent' : 'the rainwater design is too small');
  if (s.waste && !s.waste.sent) out.push('the building waste plan has to be sent');
  return out;
}
const andList = (l: string[]) => (l.length < 2 ? l.join('') : `${l.slice(0, -1).join(', ')} and ${l[l.length - 1]}`);
const starts = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);

/** A stage of the works that waits for its inspection. */
function stageNext(a: BpmApplication, citizen: boolean): BpmNext | null {
  const n = a.site?.stageNotices.find((x) => x.state === 'WAITING');
  if (!n) return null;
  if (citizen) return { tone: 'info', icon: 'ri-ruler-2-line', title: `${n.en}: inspection by ${dayText(n.dueAt)}`, text: n.thirdName ? `${n.thirdName} inspects it for the city. Keep the site open.` : 'The town planning section comes to measure it. Keep the site open.' };
  return { tone: n.late ? 'problem' : 'info', icon: 'ri-ruler-2-line', title: `${n.late ? 'Late: inspect' : 'Inspect'} the ${n.en.charAt(0).toLowerCase()}${n.en.slice(1)} by ${dayText(n.dueAt)}`,
    text: `${n.signedBy} certified ${sqm(n.measuredSqm)}.${n.why ? ` ${n.why}.` : ''}${n.thirdName ? ` Given to ${n.thirdName}.` : ''}` };
}

function mortgageNext(m: BpmMortgage, citizen: boolean): BpmNext | null {
  const area = `${m.neededSqm} sq m`;
  if (m.state === 'DUE') return { tone: 'pending', icon: 'ri-bank-line', title: citizen ? `Mortgage ${area} to the city before you build` : `Waiting for the mortgage deed`,
    text: `${m.pct}% of the built-up area (${area}) is mortgaged to the city by a registered deed. It is freed with the occupancy certificate.` };
  if (m.state === 'GIVEN') return citizen ? { tone: 'info', icon: 'ri-bank-line', title: 'Your mortgage deed is being checked', text: 'Work can start once the deed is found in order.' }
    : { tone: 'pending', icon: 'ri-bank-line', title: 'Check the mortgage deed', text: `Deed ${m.deedNo} for ${m.areaSqm} sq m, ${m.where}. Work cannot start before it is in order.` };
  if (m.state === 'SENT_BACK') return { tone: 'problem', icon: 'ri-bank-line', title: citizen ? 'Correct the mortgage deed' : 'The mortgage deed was sent back', text: m.remark || '' };
  return null;
}

function finishedNext(a: BpmApplication, c: BpmCompletion, citizen: boolean): BpmNext {
  const what = c.kind === 'PART' ? c.partName || 'The finished part' : 'The building';
  if (c.state === 'NOTICE') return { tone: 'info', icon: 'ri-ruler-2-line', title: citizen ? 'We will inspect what you finished' : `Inspect ${c.kind === 'PART' ? c.partName : 'the finished building'}`,
    text: `${what}: ${sqm(c.declaredSqm)}. The certificate is due by ${dayText(c.dueAt)}.` };
  if (c.state === 'FIX') return { tone: 'problem', icon: 'ri-tools-line', title: citizen ? 'Put right what the inspection found' : 'The owner has things to put right',
    text: citizen ? 'We inspect again once it is done. The points are listed below.' : `Inspect again once it is done${c.planningCase ? '. Town Planning has the case' : ''}.` };
  if (a.waits.length) return { tone: 'pending', icon: 'ri-file-copy-2-line', title: 'Inspected and in order', text: `Still to come: ${a.waits.join('. ')}.` };
  return { tone: 'done', icon: 'ri-home-smile-line', title: citizen ? 'Everything is in order' : c.kind === 'PART' ? `Ready: certificate for ${c.partName}` : 'Ready for the occupancy certificate',
    text: citizen ? 'Your certificate will be issued shortly.' : 'Built as permitted, papers in and nothing owed.' };
}

/** What happens next, in a sentence: worded for the town planning section, or for the owner when citizen is true. */
export function bpmNext(a: BpmApplication, citizen = false): BpmNext {
  const missing = a.checklist.filter((c) => c.ok === false).length, refused = a.nocs.filter((n) => n.state === 'REFUSED').length;
  switch (a.status) {
    case 'FEE_DUE':
      if (a.can?.sign) return { tone: 'pending', icon: 'ri-quill-pen-line', title: citizen ? 'Sign the undertakings, then pay' : 'The owner has to sign the undertakings',
        text: `Four promises about the land and the works, signed with a code sent to ${citizen ? 'your' : 'the owner’s'} phone${citizen ? '' : ' or on paper here'}. The fee of ${rupees(a.fee)} can be paid after that.` };
      return { tone: 'pending', icon: 'ri-wallet-3-line', title: `${rupees(a.fee)} to pay`,
        text: a.route === 'SINGLE_WINDOW' ? 'Once the fee is paid, the plan goes to scrutiny and a site visit.'
          : 'Pay the fee and the permit is issued straight away, on the owner\'s self-certification.' };
    case 'SCRUTINY':
      if (a.shortfall?.state === 'OPEN') return shortfallNext(a, a.shortfall, citizen);
      return citizen
        ? { tone: 'info', icon: 'ri-file-search-line', title: 'Your plan is being checked', text: `The town planning section will visit the site. A decision is due by ${dayText(a.decisionDue)}.${siteWaits(a).length ? ` Meanwhile, ${andList(siteWaits(a))}.` : ''}` }
        : { tone: a.daysLeft != null && a.daysLeft <= 7 ? 'problem' : 'info', icon: 'ri-calendar-event-line', title: 'Book the site inspection',
          text: `${a.site?.visitBy ? `The visit is due by ${dayText(a.site.visitBy)}. ` : ''}${leftText(a)}` };
    case 'INSPECTION':
      if (a.shortfall?.state === 'OPEN') return shortfallNext(a, a.shortfall, citizen);
      if (!a.inspectedAt) return { tone: 'info', icon: 'ri-map-pin-user-line', title: `Site visit on ${dayText(a.inspectionAt)}`,
        text: citizen ? 'Keep the plot open and the original documents ready.' : `Check the site and ${a.checklist.length} documents and record what was found. ${leftText(a)}` };
      if (missing) return { tone: 'problem', icon: 'ri-error-warning-line', title: `${missing} ${missing === 1 ? 'check' : 'checks'} failed at the site`,
        text: citizen ? 'The town planning section will tell you what to fix.' : 'Reject with the reason, or inspect again once the owner fixes it.' };
      if (refused) return { tone: 'problem', icon: 'ri-file-damage-line', title: `${plural(refused, 'department')} refused the NOC`,
        text: citizen ? 'The town planning section will tell you what to change.' : 'Ask again once the reason is dealt with, or reject the application.' };
      if (a.nocsPending) return { tone: a.nocsLate ? 'problem' : 'pending', icon: 'ri-file-copy-2-line', title: `Waiting for ${a.nocsPending} ${a.nocsPending === 1 ? 'NOC' : 'NOCs'}${a.nocsLate ? `, ${a.nocsLate} late` : ''}`,
        text: citizen ? 'Other departments must clear the building before the permit is issued.' : `Late departments are reminded by themselves. The permit can be issued once all are in. ${leftText(a)}` };
      if (a.waits.length) return { tone: 'pending', icon: 'ri-error-warning-line', title: 'Not ready to approve yet', text: `${a.waits.join('. ')}.` };
      return { tone: 'done', icon: 'ri-shield-check-line', title: citizen ? 'Site visit passed' : 'Ready to approve', text: citizen ? 'Your permit will be issued shortly.' : 'Site, documents and every NOC are in order.' };
    case 'APPROVED': {
      if (!citizen && a.deemed) return { tone: 'pending', icon: 'ri-scales-3-line', title: 'Approved by law after 21 days',
        text: `No decision was made in time, so the permit was granted automatically. Revoke it by ${dayText(a.deemedRevokeBy)} if it was got by misrepresentation.` };
      if (!citizen && a.objectionsOpen) return { tone: 'problem', icon: 'ri-discuss-line', title: `${plural(a.objectionsOpen, 'objection')} to answer`,
        text: 'Someone says what the owner declared is not true. Check it on site before the plan is marked as verified.' };
      if (!citizen && a.postCheckDue) return { tone: 'pending', icon: 'ri-search-eye-line', title: `Verify the self-certified plan by ${dayText(a.postCheckBy)}`,
        text: 'Instant permits are checked after issue. Visit the site; revoke the permit if the self-certification was false.' };
      const m = a.mortgage && mortgageNext(a.mortgage, citizen);
      if (m) return m;
      if (a.site?.startWaits.length) return { tone: 'pending', icon: 'ri-list-check-2', title: citizen ? 'Before you start work' : 'Work cannot start yet', text: `${a.site.startWaits.join('. ')}.` };
      return { tone: 'done', icon: 'ri-file-shield-2-line', title: 'Permit issued',
        text: citizen ? `Tell the town planning section before work starts. Valid until ${dayText(a.validUntil)}.` : `Valid until ${dayText(a.validUntil)}. Waiting for the owner's commencement notice.` };
    }
    case 'CONSTRUCTION': {
      if (a.penaltyDue > 0) return { tone: 'problem', icon: 'ri-scales-3-line', title: `${rupees(a.penaltyDue)} to pay for building more than the plan`,
        text: 'The charge has to be paid before the occupancy certificate.' };
      if (!citizen && a.objectionsOpen) return { tone: 'problem', icon: 'ri-discuss-line', title: `${plural(a.objectionsOpen, 'objection')} to answer`, text: 'Someone says what the owner declared is not true. Check it on site.' };
      const c = openNotice(a);
      if (c) return finishedNext(a, c, citizen);
      const waiting = stageNext(a, citizen);
      if (waiting) return waiting;
      if (a.nextStage) return { tone: 'info', icon: 'ri-ruler-2-line', title: `${a.nextStage.en} inspection next`,
        text: citizen ? `${a.can?.stageNotice ? 'Tell us when it is reached. Your engineer certifies it, and we inspect the riskier ones.' : 'The town planning section checks the building at each stage.'}${a.can?.complete.length ? ' If a part is finished, you can ask for its certificate.' : ''}` : `Measure the ${a.nextStage.measures === 'groundCover' ? 'footprint' : 'built-up area'} on site and compare it with the plan.` };
      return { tone: 'pending', icon: 'ri-home-smile-line', title: citizen ? 'Tell us when the building is finished' : 'Waiting for the completion notice',
        text: 'The as-built drawings and safety certificates go with it. The occupancy certificate follows an inspection.' };
    }
    case 'OC_ISSUED':
      return { tone: 'done', icon: 'ri-home-smile-line', title: 'Occupancy certificate issued', text: `${a.ocNo} on ${dayText(a.ocIssuedAt)}. The building may be lived in.` };
    case 'REJECTED':
    case 'REVOKED': {
      const revoked = a.status === 'REVOKED', why = a.decisionRemark || '';
      if (a.appeal?.state === 'FILED') return { tone: 'pending', icon: 'ri-scales-3-line', title: citizen ? 'Your appeal is being decided' : 'An appeal is waiting', text: `${a.appeal.appealNo}, to be decided by ${dayText(a.appeal.dueAt)}. ${why}` };
      return { tone: revoked ? 'problem' : 'neutral', icon: revoked ? 'ri-forbid-line' : 'ri-close-circle-line', title: revoked ? 'Permit revoked' : 'Not approved',
        text: a.appealBy ? `${why}${/[.!?]$/.test(why) ? '' : '.'} ${citizen ? 'You' : 'The applicant'} can appeal until ${dayText(a.appealBy)}.` : why };
    }
    default:
      return { tone: 'neutral', icon: 'ri-information-line', title: statusText(a.status), text: dateTimeText(a.createdAt) };
  }
}
