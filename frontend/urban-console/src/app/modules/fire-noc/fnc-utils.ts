import { FeeMoney } from '../../shared/fee-desk/fee-utils';
import { PjTone } from '../../shared/ui';
import type { FncFinding, FncQuery, FncVisit } from './fnc-safety';

/** A figure taken while looking: `least` or `most` decides whether it is in order. */
export interface FncMeasure { en: string; unit: string; least?: number; most?: number }
export interface FncCheck { code: string; en: string; ok?: boolean | null; from?: string; measure?: FncMeasure | null; /** How it was found the last time. */ was?: boolean | null }
export interface FncEvent { at: string; by: string; action: string; remark: string }
export interface FncApplication {
  id: string; appNo: string; kind: string; buildingName: string; address: string; wardNo: number | null; lat: number | null; lng: number | null;
  occupancy: string; occupancyEn: string; heightM: number; floors: number; builtUpSqm: number; occupants: number;
  hazardousStorage: string | null; eventFrom: string | null; eventTo: string | null; applicantName: string; applicantMobile: string | null;
  channel: string; riskScore: number; riskGrade: string; riskReasons: { text: string; points: number }[]; fee: number;
  feePaidAt: string | null; feeRef: string | null; status: string; inspectionAt: string | null; inspectorName: string | null;
  inspectedAt: string | null; inspectionRemark: string | null; checklist: FncCheck[]; decisionRemark: string | null;
  certificateNo: string | null; verifyCode: string | null; issuedAt: string | null; issuedByName: string | null; validUntil: string | null;
  expiresInDays: number | null; events: FncEvent[]; createdAt: string;
  /** The property (Property Tax UPIN) the NOC belongs to, so Trade Licences and Building Permission can find it. */
  propertyUpin?: string | null;
  /** FNC-N02: whether the state's rules require a NOC for this building, why, and who issues it by height. */
  nocRequired?: boolean; applicabilityReason?: string; issuingAuthority?: string;
  /** FNC-N08: the date by which measures found missing at the inspection must be in place. */
  deficiencyDueAt?: string | null;
  /** True when this officer recorded the inspection: another officer issues the NOC (a second check). */
  issueNeedsAnotherOfficer?: boolean;
  can?: { pay: boolean; schedule: boolean; inspect: boolean; issue: boolean; reject: boolean; reinspect?: boolean; plan?: boolean; ask?: boolean; answer?: boolean; renew?: boolean };
  /** By when the fire cell must decide, and the days left; set once the fee is paid. */
  decisionDue?: string | null; daysLeft?: number | null;
  /** The building permit application that asked for this NOC. */
  permitAppNo?: string | null;
  /** A new building's fire plan, block by block, and how it measures up to the building code. */
  plan?: { site: Record<string, number | null>; blocks: FncBlock[] } | null; planChecks?: FncPlanCheck[]; planOk?: boolean; planAt?: string | null; planNeeded?: boolean;
  /** The systems tried on site before a building is occupied. */
  tests?: FncTest[];
  money?: FeeMoney;
  /** What was asked of the applicant; the time to decide stops while one is open. */
  queries?: FncQuery[]; waitingForAnswer?: boolean; visits?: FncVisit[]; findings?: FncFinding[]; renewedBy?: string | null;
  renewal?: { fromAppNo: string; contractor: string; contractNo: string; contractTo: string; testedOn: string; papers: string[] } | null;
  establishment?: { kind: string; part: string; usageCode: string | null; beds: number | null; licenceNo: string | null } | null;
}
export interface FncPlanCheck { block: string | null; code: string; en: string; required: string; proposed: string; state: string }
export interface FncBlock {
  name: string; heightM: number; floors: number; builtUpSqm: number; floorSqm: number; exits: number | null; staircases: number | null; stairWidthM: number | null; travelM: number | null; refugeAreas: number | null; fireLifts: number | null;
  hydrants: boolean | null; sprinklers: boolean | null; alarms: boolean | null;
}
export interface FncTest { code: string; en: string; unit?: string; least?: number; ok: boolean | null; reading: number | null }
export interface FncOccupancy { code: string; en: string; te?: string; points: number }
export interface FncSetup { occupancies: FncOccupancy[]; checklist: FncCheck[]; fees: any; riskBands: number[]; validityYears: any; staff: boolean; cashier?: boolean; chief?: boolean;
  checklistMore?: (FncCheck & { occupancies: string[] })[]; establishments?: { code: string; en: string; te?: string; occupancy: string; beds?: boolean; from?: { beds?: number; heightM?: number; sqm?: number } }[]; reminderDays?: number;
  visits?: { radiusM: number; gpsSlackM: number }; causes?: { code: string; en: string }[]; enforce?: { source: string; notices: { code: string; en: string; days: number; says: string }[]; cuts: { code: string; en: string; to: string }[] };
}

export const GRADES = ['LOW', 'MODERATE', 'HIGH', 'SEVERE'];
const GRADE_TEXT: { [g: string]: string } = { LOW: 'Low', MODERATE: 'Moderate', HIGH: 'High', SEVERE: 'Severe' };
/** The CSS custom property that colours each grade (from tokens.scss). */
export const GRADE_VAR: { [g: string]: string } = {
  LOW: '--pj-done-ink', MODERATE: '--pj-saffron', HIGH: '--pj-svc-trl', SEVERE: '--pj-svc-fnc',
};

export function gradeText(g: string): string {
  return GRADE_TEXT[g] || g;
}

export function gradeTone(g: string): PjTone {
  return g === 'LOW' ? 'done' : g === 'MODERATE' ? 'pending' : 'problem';
}

const STATUS: { [s: string]: [string, PjTone] } = {
  FEE_DUE: ['Fee to pay', 'pending'], SCRUTINY: ['Being checked', 'info'], INSPECTION: ['Inspection', 'info'],
  ISSUED: ['NOC issued', 'done'], REJECTED: ['Rejected', 'neutral'], WITHDRAWN: ['Taken back', 'problem'],
};

export function statusText(s: string): string {
  return STATUS[s]?.[0] || s;
}

export function statusTone(a: Pick<FncApplication, 'status' | 'expiresInDays'>): PjTone {
  if (a.status === 'ISSUED' && a.expiresInDays != null && a.expiresInDays < 0) return 'problem';
  return STATUS[a.status]?.[1] || 'neutral';
}

const KIND: { [k: string]: string } = { PROVISIONAL: 'Provisional NOC', FINAL: 'Final (occupancy) NOC', RENEWAL: 'Renewal', ESTABLISHMENT: 'Hotel, school or other establishment', EVENT: 'Event / temporary structure' };
export const KINDS = Object.keys(KIND);
export function kindText(k: string): string {
  return KIND[k] || k;
}

const ACTIONS: { [a: string]: string } = {
  RECEIVED: 'Application received', FEE_PAID: 'Fee paid', INSPECTION_SET: 'Inspection set', INSPECTED: 'Inspection done',
  DEFICIENCY_NOTICE: 'Told what to fix', REINSPECTION_SET: 'Re-inspection set', ISSUED: 'Fire NOC issued', REJECTED: 'Rejected',
  PLAN_CHECKED: 'Fire plan checked', PROPERTY_FOUND: 'Property found', REFUND_ASKED: 'Refund asked for', QUESTION: 'Question to the applicant', ANSWERED: 'Question answered', MEASURES_FIXED: 'Said to be put right', RENEWAL_ASKED: 'Renewal asked for', RESTORED: 'NOC in force again', WITHDRAWN: 'NOC taken back',
};
export function actionText(a: string): string {
  return ACTIONS[a] || a;
}

/** Short Indian money for headline figures: Rs 10.4 lakh, Rs 1.2 crore. */
export function rupeesShort(n: number | null | undefined): string {
  if (n == null) return '–';
  if (n >= 1e7) return `Rs ${(n / 1e7).toFixed(1).replace(/\.0$/, '')} crore`;
  if (n >= 1e5) return `Rs ${(n / 1e5).toFixed(1).replace(/\.0$/, '')} lakh`;
  return rupees(n);
}

export function rupees(n: number | null | undefined): string {
  if (n == null) return '–';
  return 'Rs ' + Math.round(n).toLocaleString('en-IN');
}

export function dayText(iso: string | null | undefined): string {
  if (!iso) return '–';
  return new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
}

/** The year is said only when it is not this one. */
export function dateTimeText(iso: string | null | undefined): string {
  if (!iso) return '–';
  const at = new Date(iso);
  return at.toLocaleString('en-IN', { day: 'numeric', month: 'short', year: at.getFullYear() === new Date().getFullYear() ? undefined : 'numeric', hour: 'numeric', minute: '2-digit' });
}

/** Reads a token's colour, for drawing on the map. */
export function tokenColour(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

export function errorText(e: any): string {
  const d = e?.error?.detail;
  if (typeof d === 'string') return d;
  if (Array.isArray(d)) return d.map((x: any) => x.msg).join('; ');
  return e?.status === 0 ? 'The server could not be reached.' : 'Something went wrong. Please try again.';
}

export interface FncStep { label: string; icon: string; state: 'done' | 'now' | 'todo' | 'stop' }
export interface FncNext { tone: string; icon: string; title: string; text: string }

/** The five stages of an application, each done, current, still to come or where it stopped. */
export function fncTrack(a: FncApplication): FncStep[] {
  if (a.planNeeded && !a.inspectionAt && !a.inspectedAt) { // a building not started yet has no site to visit: its plan is checked instead
    const over = ['ISSUED', 'EXPIRED', 'REJECTED'].includes(a.status), plan = a.planOk ? 'done' : over ? 'todo' : a.planAt ? 'stop' : 'now';
    return [
      { label: 'Fire plan', icon: 'ri-draft-line', state: plan },
      { label: 'Fee', icon: 'ri-money-rupee-circle-line', state: a.feePaidAt ? 'done' : a.planOk ? 'now' : 'todo' },
      { label: 'NOC', icon: 'ri-award-line', state: a.status === 'REJECTED' ? 'stop' : over ? 'done' : a.feePaidAt && a.planOk ? 'now' : 'todo' },
    ];
  }
  const steps = [
    { label: 'Fee', icon: 'ri-money-rupee-circle-line' }, { label: 'Documents', icon: 'ri-file-search-line' },
    { label: 'Inspection', icon: 'ri-calendar-check-line' }, { label: 'Checked', icon: 'ri-clipboard-line' }, { label: 'NOC', icon: 'ri-award-line' },
  ];
  if (a.status === 'REJECTED') {
    const reached = a.inspectedAt ? 3 : a.inspectionAt ? 2 : a.feePaidAt ? 1 : 0;
    return steps.map((s, i) => ({ ...s, state: i < reached ? 'done' : i === reached ? 'stop' : 'todo' }));
  }
  const order = ['FEE_DUE', 'SCRUTINY', 'INSPECTION', 'INSPECTED', 'ISSUED'];
  const at = a.status === 'INSPECTION' && a.inspectedAt ? 3 : order.indexOf(a.status);
  return steps.map((s, i) => ({ ...s, state: a.status === 'ISSUED' || (a.status === 'WITHDRAWN' && i < 4) || i < at ? 'done' : a.status === 'WITHDRAWN' ? 'stop' : i === at ? 'now' : 'todo' }));
}

/** What happens next, in a sentence: worded for the fire cell, or for the applicant when citizen is true. */
export function fncNext(a: FncApplication, citizen = false): FncNext {
  const missing = a.checklist.filter((c) => c.ok === false).length + (a.tests || []).filter((t) => t.ok === false).length;
  const short = (a.planChecks || []).filter((c) => c.state !== 'OK').length;
  const asked = a.queries?.find((q) => !q.answeredAt);
  if (asked && ['SCRUTINY', 'INSPECTION'].includes(a.status)) return { tone: 'pending', icon: 'ri-question-answer-line', title: citizen ? 'The fire cell asks you something' : 'Waiting for the applicant’s answer', text: citizen ? asked.question : `Asked on ${dayText(asked.askedAt)}: ${asked.question.replace(/([^.?!])$/, '$1.')} The time to decide has stopped.` };
  const due = a.decisionDue ? (a.daysLeft != null && a.daysLeft < 0 ? `The decision was due on ${dayText(a.decisionDue)}.` : `Decide by ${dayText(a.decisionDue)}.`) : '';
  if (a.planNeeded && ['FEE_DUE', 'SCRUTINY'].includes(a.status) && !a.planOk) {
    if (!a.planAt) return { tone: 'pending', icon: 'ri-draft-line', title: citizen ? 'Give the fire plan' : 'Waiting for the fire plan',
      text: `${citizen ? 'Tell us the exits, stairs and fire systems of each block. ' : ''}It is checked against the building code straight away.${citizen ? '' : ' ' + due}` };
    return { tone: 'problem', icon: 'ri-draft-line', title: `${short} ${short === 1 ? 'point' : 'points'} short of the building code`,
      text: citizen ? 'Correct the fire plan and send it again. The NOC can be given once every point is met.' : `The NOC cannot be given before the plan is corrected. ${due}` };
  }
  switch (a.status) {
    case 'FEE_DUE':
      return { tone: 'pending', icon: 'ri-wallet-3-line', title: `${rupees(a.fee)} to pay`,
        text: citizen ? 'Pay the fee and your application goes to the fire cell.' : 'The application goes to the fire cell once the fee is paid.' };
    case 'SCRUTINY':
      if (a.planNeeded) return citizen
        ? { tone: 'done', icon: 'ri-shield-check-line', title: 'Your fire plan meets the building code', text: a.decisionDue ? `The fire cell decides by ${dayText(a.decisionDue)}.` : 'The fire cell decides next.' }
        : { tone: a.daysLeft != null && a.daysLeft <= 2 ? 'problem' : 'done', icon: 'ri-shield-check-line', title: 'Fire plan in order: ready to issue', text: `Every block meets the building code. A site visit is not needed before building starts. ${due}` };
      return citizen
        ? { tone: 'info', icon: 'ri-file-search-line', title: 'The fire cell is checking your documents', text: 'They will fix a date for the joint inspection and tell you.' }
        : { tone: 'info', icon: 'ri-calendar-event-line', title: 'Book the joint inspection', text: `Fee paid and documents in. Fix a date with the fire service. ${due}`.trim() };
    case 'INSPECTION':
      if (!a.inspectedAt) return { tone: 'info', icon: 'ri-calendar-check-line', title: `Inspection on ${dateTimeText(a.inspectionAt)}`,
        text: citizen ? `Keep the premises open. The team will check ${a.checklist.length} safety measures.` : `Check the ${a.checklist.length} safety measures on site and record what was found.` };
      if (missing) {
        const by = a.deficiencyDueAt ? ` by ${dayText(a.deficiencyDueAt)}` : '';
        return { tone: 'problem', icon: 'ri-error-warning-line', title: `${missing} safety ${missing === 1 ? 'measure' : 'measures'} not in order`,
          text: citizen ? `Fix this${by} and the fire cell will inspect again.` : `The owner has to fix this${by}. Book a re-inspection once it is done.` };
      }
      if (!citizen && a.issueNeedsAnotherOfficer) return { tone: 'info', icon: 'ri-user-shared-line', title: 'Ready for a second officer',
        text: 'You recorded this inspection, so another fire officer or the Commissioner issues the NOC.' };
      return { tone: 'done', icon: 'ri-shield-check-line', title: citizen ? 'Inspection passed' : 'Ready to issue',
        text: citizen ? 'Every safety measure was in place. Your NOC will be issued shortly.' : 'Every safety measure was found in place at the inspection.' };
    case 'WITHDRAWN':
      return { tone: 'problem', icon: 'ri-lock-line', title: 'This NOC is taken back', text: citizen ? 'The building was ordered to close. Put right what the order names, then write to the fire cell.' : 'The building was ordered to close. The NOC is in force again when the case is closed, if its time has not run out.' };
    case 'ISSUED':
      if (a.renewedBy) return { tone: 'info', icon: 'ri-refresh-line', title: 'A renewal is on its way', text: `Application ${a.renewedBy}. This NOC stays in force until ${dayText(a.validUntil)}.` };
      if (a.expiresInDays != null && a.expiresInDays < 0) return { tone: 'problem', icon: 'ri-alarm-warning-line', title: `Ended on ${dayText(a.validUntil)}`, text: citizen ? 'Renew it before you use the building.' : 'The owner has to renew it.' };
      if (a.expiresInDays != null && a.expiresInDays <= 60) return { tone: 'pending', icon: 'ri-alarm-warning-line', title: `Expires in ${a.expiresInDays} days`,
        text: 'Apply for a renewal now so your premises stay covered.' };
      return { tone: 'done', icon: 'ri-award-line', title: 'Fire NOC issued', text: `Valid until ${dayText(a.validUntil)}.` };
    case 'REJECTED':
      return { tone: 'neutral', icon: 'ri-close-circle-line', title: 'Not approved', text: a.decisionRemark || '' };
    default:
      return { tone: 'neutral', icon: 'ri-information-line', title: statusText(a.status), text: '' };
  }
}
