import { PjTone } from '../../shared/ui';

export interface FncCheck { code: string; en: string; ok?: boolean | null; from?: string }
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
  can?: { pay: boolean; schedule: boolean; inspect: boolean; issue: boolean; reject: boolean; reinspect?: boolean };
}
export interface FncOccupancy { code: string; en: string; te?: string; points: number }
export interface FncSetup { occupancies: FncOccupancy[]; checklist: FncCheck[]; fees: any; riskBands: number[]; validityYears: any; staff: boolean }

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
  FEE_DUE: ['Fee to pay', 'pending'], SCRUTINY: ['Document check', 'info'], INSPECTION: ['Inspection', 'info'],
  ISSUED: ['NOC issued', 'done'], REJECTED: ['Rejected', 'neutral'],
};

export function statusText(s: string): string {
  return STATUS[s]?.[0] || s;
}

export function statusTone(a: Pick<FncApplication, 'status' | 'expiresInDays'>): PjTone {
  if (a.status === 'ISSUED' && a.expiresInDays != null && a.expiresInDays < 0) return 'problem';
  return STATUS[a.status]?.[1] || 'neutral';
}

const KIND: { [k: string]: string } = { PROVISIONAL: 'Provisional NOC', FINAL: 'Final (occupancy) NOC', RENEWAL: 'Renewal', EVENT: 'Event / temporary structure' };
export const KINDS = Object.keys(KIND);
export function kindText(k: string): string {
  return KIND[k] || k;
}

const ACTIONS: { [a: string]: string } = {
  RECEIVED: 'Application received', FEE_PAID: 'Fee paid', INSPECTION_SET: 'Inspection set', INSPECTED: 'Inspection done',
  DEFICIENCY_NOTICE: 'Told what to fix', REINSPECTION_SET: 'Re-inspection set', ISSUED: 'Fire NOC issued', REJECTED: 'Rejected',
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

export function dateTimeText(iso: string | null | undefined): string {
  if (!iso) return '–';
  return new Date(iso).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' });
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
  return steps.map((s, i) => ({ ...s, state: a.status === 'ISSUED' || i < at ? 'done' : i === at ? 'now' : 'todo' }));
}

/** What happens next, in a sentence: worded for the fire cell, or for the applicant when citizen is true. */
export function fncNext(a: FncApplication, citizen = false): FncNext {
  const missing = a.checklist.filter((c) => c.ok === false).length;
  switch (a.status) {
    case 'FEE_DUE':
      return { tone: 'pending', icon: 'ri-wallet-3-line', title: `${rupees(a.fee)} to pay`,
        text: citizen ? 'Pay the fee and your application goes to the fire cell.' : 'The application goes to the fire cell once the fee is paid.' };
    case 'SCRUTINY':
      return citizen
        ? { tone: 'info', icon: 'ri-file-search-line', title: 'The fire cell is checking your documents', text: 'They will fix a date for the joint inspection and tell you.' }
        : { tone: 'info', icon: 'ri-calendar-event-line', title: 'Book the joint inspection', text: 'Fee paid and documents in. Fix a date with the fire service.' };
    case 'INSPECTION':
      if (!a.inspectedAt) return { tone: 'info', icon: 'ri-calendar-check-line', title: `Inspection on ${dateTimeText(a.inspectionAt)}`,
        text: citizen ? `Keep the premises open. The team will check ${a.checklist.length} safety measures.` : `Check the ${a.checklist.length} safety measures on site and record what was found.` };
      if (missing) {
        const by = a.deficiencyDueAt ? ` by ${dayText(a.deficiencyDueAt)}` : '';
        return { tone: 'problem', icon: 'ri-error-warning-line', title: `${missing} safety ${missing === 1 ? 'measure' : 'measures'} missing`,
          text: citizen ? `Put them in place${by} and the fire cell will inspect again.` : `The owner has to put them in place${by}. Book a re-inspection once they are fixed.` };
      }
      if (!citizen && a.issueNeedsAnotherOfficer) return { tone: 'info', icon: 'ri-user-shared-line', title: 'Ready for a second officer',
        text: 'You recorded this inspection, so another fire officer or the Commissioner issues the NOC.' };
      return { tone: 'done', icon: 'ri-shield-check-line', title: citizen ? 'Inspection passed' : 'Ready to issue',
        text: citizen ? 'Every safety measure was in place. Your NOC will be issued shortly.' : 'Every safety measure was found in place at the inspection.' };
    case 'ISSUED':
      if (a.expiresInDays != null && a.expiresInDays <= 60) return { tone: 'pending', icon: 'ri-alarm-warning-line', title: `Expires in ${a.expiresInDays} days`,
        text: 'Apply for a renewal now so your premises stay covered.' };
      return { tone: 'done', icon: 'ri-award-line', title: 'Fire NOC issued', text: `Valid until ${dayText(a.validUntil)}.` };
    case 'REJECTED':
      return { tone: 'neutral', icon: 'ri-close-circle-line', title: 'Not approved', text: a.decisionRemark || '' };
    default:
      return { tone: 'neutral', icon: 'ri-information-line', title: statusText(a.status), text: '' };
  }
}
