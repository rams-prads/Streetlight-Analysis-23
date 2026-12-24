import { PjTone } from '../../shared/ui';

export { rupees, rupeesShort, dayText, dateTimeText, errorText, tokenColour } from '../fire-noc/fnc-utils';
import { dayText, dateTimeText, rupees } from '../fire-noc/fnc-utils';

export interface BpmRule { code: string; en: string; required: string; proposed: string; ok: boolean }
export interface BpmNoc { code: string; en: string; why: string; ref: string | null; at: string | null }
export interface BpmFeeLine { en: string; amount: number; basis: string }
export interface BpmCheck { code: string; en: string; ok?: boolean | null }
export interface BpmStage { stage: string; en: string; at: string; by: string; approvedSqm: number; measuredSqm: number; deviationPct: number; ok: boolean; remark: string | null; penalty: number }
export interface BpmEvent { at: string; by: string; action: string; remark: string }
/** What Town Planning's map says of the place, and what an officer has to confirm there. */
export interface BpmPlanning { verdict: string; headline: string; approximate: boolean; doubts: string[] }
export interface BpmApplication {
  planning?: BpmPlanning | null;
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
  daysOpen: number | null; deemed: boolean; deemedRevokeBy: string | null; decisionDue: string | null; daysLeft: number | null;
  postCheckedAt: string | null; postCheckBy: string | null; postCheckDue: boolean;
  can?: { pay: boolean; schedule: boolean; inspect: boolean; noc: boolean; approve: boolean; reject: boolean; commence: boolean; stage: boolean; oc: boolean; revoke: boolean; postcheck: boolean };
}
/** One rule the module applies, and whether it is official, only reported in the press, or a sample the city must replace. */
export interface BpmSource { code: string; en: string; value: string; status: 'official' | 'reported' | 'sample'; source: string; url: string }
export interface BpmSetup {
  zones: { code: string; en: string; uses: string[] }[]; uses: { code: string; en: string; parkingPer100Sqm: number }[];
  routes: any; rules: any; nocs: any[]; fees: any; deviation: any; checklist: BpmCheck[]; stages: any[]; validityYears: number; staff: boolean;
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
export function statusTone(a: Pick<BpmApplication, 'status' | 'penalty' | 'penaltyPaidAt'>): PjTone {
  if (a.status === 'CONSTRUCTION' && a.penalty > 0 && !a.penaltyPaidAt) return 'problem';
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

/** What happens next, in a sentence: worded for the town planning section, or for the owner when citizen is true. */
export function bpmNext(a: BpmApplication, citizen = false): BpmNext {
  const missing = a.checklist.filter((c) => c.ok === false).length;
  const penaltyDue = a.penalty > 0 && !a.penaltyPaidAt;
  switch (a.status) {
    case 'FEE_DUE':
      return { tone: 'pending', icon: 'ri-wallet-3-line', title: `${rupees(a.fee)} to pay`,
        text: a.route === 'SINGLE_WINDOW' ? 'Once the fee is paid, the plan goes to scrutiny and a site visit.'
          : 'Pay the fee and the permit is issued straight away, on the owner\'s self-certification.' };
    case 'SCRUTINY':
      return citizen
        ? { tone: 'info', icon: 'ri-file-search-line', title: 'Your plan is being checked', text: `The town planning section will visit the site. A decision is due within 21 days of payment.` }
        : { tone: a.daysLeft != null && a.daysLeft <= 7 ? 'problem' : 'info', icon: 'ri-calendar-event-line', title: 'Book the site inspection',
          text: `${leftText(a)} Visit the site and check the documents.` };
    case 'INSPECTION':
      if (!a.inspectedAt) return { tone: 'info', icon: 'ri-map-pin-user-line', title: `Site visit on ${dayText(a.inspectionAt)}`,
        text: citizen ? 'Keep the plot open and the original documents ready.' : `Check the site and ${a.checklist.length} documents and record what was found. ${leftText(a)}` };
      if (missing) return { tone: 'problem', icon: 'ri-error-warning-line', title: `${missing} ${missing === 1 ? 'check' : 'checks'} failed at the site`,
        text: citizen ? 'The town planning section will tell you what to fix.' : 'Reject with the reason, or inspect again once the owner fixes it.' };
      if (a.nocsPending) return { tone: 'pending', icon: 'ri-file-copy-2-line', title: `Waiting for ${a.nocsPending} ${a.nocsPending === 1 ? 'NOC' : 'NOCs'}`,
        text: citizen ? 'Other departments must clear the building before the permit is issued.' : `Record each NOC as it comes in. The permit can be issued once all are in. ${leftText(a)}` };
      return { tone: 'done', icon: 'ri-shield-check-line', title: citizen ? 'Site visit passed' : 'Ready to approve', text: citizen ? 'Your permit will be issued shortly.' : 'Site, documents and every NOC are in order.' };
    case 'APPROVED':
      if (!citizen && a.deemed) return { tone: 'pending', icon: 'ri-scales-3-line', title: 'Approved by law after 21 days',
        text: `No decision was made in time, so the permit was granted automatically. Revoke it by ${dayText(a.deemedRevokeBy)} if it was got by misrepresentation.` };
      if (!citizen && a.postCheckDue) return { tone: 'pending', icon: 'ri-search-eye-line', title: `Verify the self-certified plan by ${dayText(a.postCheckBy)}`,
        text: 'Instant permits are checked after issue. Visit the site; revoke the permit if the self-certification was false.' };
      return { tone: 'done', icon: 'ri-file-shield-2-line', title: 'Permit issued',
        text: citizen ? `Tell the town planning section before work starts. Valid until ${dayText(a.validUntil)}.` : `Valid until ${dayText(a.validUntil)}. Waiting for the owner's commencement notice.` };
    case 'CONSTRUCTION':
      if (penaltyDue) return { tone: 'problem', icon: 'ri-scales-3-line', title: `Deviation: ${rupees(a.penalty)} penalty`,
        text: 'The building is bigger than the plan allows. The compounding penalty must be paid before the occupancy certificate.' };
      if (a.nextStage) return { tone: 'info', icon: 'ri-ruler-2-line', title: `${a.nextStage.en} inspection next`,
        text: citizen ? 'The town planning section checks the building at each stage.' : `Measure the ${a.nextStage.measures === 'groundCover' ? 'footprint' : 'built-up area'} on site and compare it with the plan.` };
      return { tone: 'done', icon: 'ri-home-smile-line', title: citizen ? 'Construction checked' : 'Ready for the occupancy certificate',
        text: a.nocsPending ? `${a.nocsPending} NOC still to come in first.` : 'Every stage matched the plan.' };
    case 'OC_ISSUED':
      return { tone: 'done', icon: 'ri-home-smile-line', title: 'Occupancy certificate issued', text: `${a.ocNo} on ${dayText(a.ocIssuedAt)}. The building may be lived in.` };
    case 'REJECTED':
      return { tone: 'neutral', icon: 'ri-close-circle-line', title: 'Not approved', text: a.decisionRemark || '' };
    case 'REVOKED':
      return { tone: 'problem', icon: 'ri-forbid-line', title: 'Permit revoked', text: a.decisionRemark || '' };
    default:
      return { tone: 'neutral', icon: 'ri-information-line', title: statusText(a.status), text: dateTimeText(a.createdAt) };
  }
}
