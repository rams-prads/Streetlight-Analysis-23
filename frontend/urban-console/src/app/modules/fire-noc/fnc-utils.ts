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
  can?: { pay: boolean; schedule: boolean; inspect: boolean; issue: boolean; reject: boolean };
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
  ISSUED: 'Fire NOC issued', REJECTED: 'Rejected',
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
