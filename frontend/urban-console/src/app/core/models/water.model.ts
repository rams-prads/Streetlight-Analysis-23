// Module 2 (WTR) - Water & Utility Billing view models. Keys match the API (camelCase).

import type { AreaBrief, ConnectionPlace } from './water-network.model';
import type { ConnectionService } from './water-service.model';

export interface WaterWard {
  wardId: string;
  wardNumber: number;
  wardName: string;
  zoneId: string;
  zoneCode: string;
  zoneName: string;
}

export interface WaterCategory {
  code: string;
  nameEn: string;
  nameTe: string;
}

export interface WaterAccess {
  username: string;
  roles: string[];
  tenantId: string;
  scope: string;
  permissions: string[];
  categories: WaterCategory[];
  wards: WaterWard[];
  noReadingReasons: string[];
  cycleMonths: number;
  upi: { vpa: string; payeeName: string };
  staffTimeoutMinutes: number;
  pipeSizes?: number[];
  meterMakes?: string[];
  roadSurfaces?: { code: string; en: string; te: string }[];
  temporaryMaxDays?: number;
}

export type PaymentState = 'PAID' | 'DUE' | 'ARREARS';

export interface ConnectionSummary {
  id: string;
  consumerNo: string;
  oldConsumerNo?: string;
  consumerName: string;
  mobileMasked?: string;
  address: string;
  doorNo?: string;
  wardId: string;
  wardNumber?: number;
  wardName?: string;
  zoneName?: string;
  categoryCode: string;
  pipeSizeMm: number;
  isMetered: boolean;
  status: string;
  latitude?: number;
  longitude?: number;
  locationPending: boolean;
  totalDue: number;
  paymentStatus: PaymentState;
}

export interface DuesStatus {
  consumerNo: string;
  status: string;
  penalty: number;
  fees: number;
  arrears: number;
  current: number;
  totalDue: number;
  advanceHeld: number;
  depositHeld: number;
  netPayable: number;
  paymentStatus: PaymentState;
  lastBillNo?: string;
  lastBillDueDate?: string;
}

export interface ConnectionDetail extends ConnectionSummary {
  network?: ConnectionPlace;
  service?: ConnectionService;
  email?: string;
  aadhaarMasked?: string;
  citizenId?: string;
  locality?: string;
  pincode?: string;
  oldAssessmentNo?: string;
  upin?: string;
  upinSource?: string;
  /** The property's rainwater structure, from Building Permissions. */
  rainwater?: { certificateNo: string | null; validTo: string | null; holdsM3: number; rechargeM3: number; ok: boolean; state: string } | null;
  supplyArea?: string;
  connectionDate: string;
  routeId?: string;
  routeCode?: string;
  routeSequence?: number;
  source: string;
  dues: DuesStatus;
  meter?: {
    id: string;
    serialNo: string;
    make: string;
    sizeMm: number;
    sealNo?: string;
    initialReading: number;
    fixedOn: string;
    status: string;
    owner?: 'CITY' | 'PRIVATE';
    accuracyClass?: string | null;
    warrantyUntil?: string | null;
    inWarranty?: boolean | null;
  } | null;
  createdAt: string;
}

export interface SlabLine {
  label: string;
  fromKl?: number;
  toKl?: number | null;
  units?: number;
  rate?: number;
  amount: number;
  pipeSizeMm?: number;
  monthlyRate?: number;
  months?: number;
  reason?: string;
}

export interface WaterBill {
  id: string;
  billNo: string;
  cycle: string;
  periodFrom: string;
  periodTo: string;
  billDate: string;
  dueDate: string;
  basis: 'ACTUAL' | 'AVERAGE' | 'FLAT';
  categoryCode: string;
  previousReading?: number | null;
  currentReading?: number | null;
  consumptionKl: number;
  slabBreakup: SlabLine[];
  waterCharge: number;
  fixedCharge: number;
  cess: number;
  /** Charges and concessions beside the water itself: sewer, meter rent and the like. */
  lines?: { component: string; labelEn: string; labelTe: string; amount: number }[];
  currentDemand: number;
  arrears: number;
  penalty: number;
  otherDues: number;
  advanceAdjusted: number;
  totalPayable: number;
  approvedAdjustments: number;
  verificationCode: string;
  consumerNo?: string;
  consumerName?: string;
  address?: string;
  doorNo?: string;
  wardNumber?: number;
  wardName?: string;
  zoneName?: string;
  pipeSizeMm?: number;
  isMetered?: boolean;
  tariffVersion?: number;
  upiUri?: string;
  verifyPath?: string;
}

export interface WaterReceipt {
  /** The day Finance saw this money reach the bank. */
  moneyRealisedOn?: string | null;
  id: string;
  receiptNo: string;
  consumerNo?: string;
  applicationNo?: string;
  /** A tanker or septic tank booking it paid for. */
  bookingNo?: string | null;
  consumerName?: string;
  address?: string;
  amount: number;
  paymentMode: string;
  channel: string;
  instrumentNo?: string;
  instrumentBank?: string;
  gatewayTxnId?: string;
  instrumentDate?: string;
  payerName?: string;
  payerMobileMasked?: string;
  allocation: { [bucket: string]: number };
  status: string;
  statusReason?: string;
  verificationCode: string;
  collectedBy: string;
  receiptDate: string;
  createdAt: string;
  verifyPath: string;
}

/** A collector's or counter's day-end closing, and the cashier's count of the cash handed over (WB-37). */
export interface WaterDayClose {
  id: string;
  collector: string;
  closeDate: string;
  receiptCount: number;
  systemCash: number;
  systemNonCash: number;
  declaredCash: number;
  receivedCash: number | null;
  variance: number | null;
  status: 'SUBMITTED' | 'VERIFIED';
  verifiedBy?: string;
  verifiedAt?: string;
  remark?: string;
}

export interface WaterReading {
  id: string;
  consumerNo?: string;
  consumerName?: string;
  cycle: string;
  readingValue?: number | null;
  previousValue?: number | null;
  consumptionKl?: number | null;
  noReadingReason?: string | null;
  readingAt: string;
  photoRef?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  source: string;
  flag: string;
  status: string;
  reviewRemark?: string | null;
  capturedBy: string;
}

export interface RouteProgress {
  id: string;
  code: string;
  name: string;
  wardId?: string;
  readerUsername?: string;
  isActive: boolean;
  cycle: string;
  totalConnections: number;
  read: number;
  noReading: number;
  pendingReview: number;
  remaining: number;
  completionPercent: number;
}

export interface WorkflowStep {
  code: string;
  label: string;
  slaHours: number;
  roles: string[];
  enabled: boolean;
  status: 'PENDING' | 'CURRENT' | 'DONE' | 'SKIPPED' | 'REJECTED';
  dueAt?: string;
  doneAt?: string;
  doneBy?: string;
  remark?: string;
  escalatedTo?: string;
}

export interface WaterApplication {
  id: string;
  applicationNo: string;
  appType: string;
  channel: string;
  consumerNo?: string;
  applicantName?: string;
  mobileMasked?: string;
  aadhaarMasked?: string;
  wardNumber?: number;
  wardName?: string;
  address?: string;
  details: any;
  documents: string[];
  warnings: { consumerNo: string; consumerName: string; address: string; reason: string; distanceM?: number }[];
  estimate?: { component: string; label: string; amount: number }[] | null;
  estimateTotal?: number | null;
  amountPaid: number;
  amountOutstanding?: number;
  steps: WorkflowStep[];
  currentStep?: string;
  status: string;
  escalationLevel: number;
  createdAt: string;
  timeline?: TimelineEntry[];
  roadCut?: { cutNo: string; state: string; stateText: string; permissionNo: string | null } | null;
}

export interface TimelineEntry {
  action: string;
  remark?: string;
  actor: string;
  at: string;
}

export interface WaterApproval {
  id: string;
  approvalType: string;
  consumerNo?: string;
  refNo?: string;
  amount?: number | null;
  details: any;
  reason: string;
  status: string;
  requestedBy: string;
  requestedAt: string;
  decidedBy?: string;
  decisionRemark?: string;
  canDecide: boolean;
}

export interface WaterComplaint {
  id: string;
  complaintNo: string;
  complaintType: string;
  source: string;
  consumerNo?: string;
  wardNumber?: number;
  wardName?: string;
  description: string;
  address?: string;
  latitude?: number;
  longitude?: number;
  photoRef?: string;
  status: string;
  slaDueAt: string;
  escalationLevel: number;
  overdue: boolean;
  closingPhotoRef?: string;
  closingRemark?: string;
  closedAt?: string;
  assignedTo?: string;
  complainantName?: string;
  complainantMobileMasked?: string;
  createdAt: string;
  timeline?: TimelineEntry[];
  // what it is and how it is handled (SRS WTR-FR-028, 029)
  callCode?: string | null;
  callNameEn?: string | null;
  callNameTe?: string | null;
  /** The complaint's number in Grievance, when it came from there: the person is told from there. */
  ticketNo?: string | null;
  /** What the person said once it was closed. */
  answer?: 'WAITING' | 'FIXED' | 'NOT_FIXED' | 'NO_ANSWER' | null;
  canAnswer?: boolean;
  reopenCount?: number;
  incident?: { incidentNo: string; title: string; status: string; etaAt: string } | null;
  // staff only
  priority?: CallPriority;
  emergency?: boolean;
  onSite?: boolean;
  respondDueAt?: string | null;
  respondedAt?: string | null;
  respondLate?: boolean;
  identifiedBy?: string | null;
  crewName?: string | null;
  possibleRepeatOf?: string | null;
  joinedTo?: string | null;
  beforePhotoRef?: string | null;
  roadCut?: boolean;
  roadNote?: string | null;
  roadRestoredAt?: string | null;
  returned?: boolean;
  firstSteps?: string | null;
  materials?: { id: string; item: string; quantity: string; unit: string; addedBy: string; addedAt: string; slipNo?: string | null }[];
  joined?: { complaintNo: string; complainantName: string | null; ticketNo: string | null; createdAt: string }[];
}

export type CallPriority = 'EMERGENCY' | 'HIGH' | 'MEDIUM' | 'LOW' | 'SERVICE';

/** One line of the call-for-service list (SRS WTR-FR-028). */
export interface WaterCallType {
  code: string;
  complaintType: string;
  nameEn: string;
  nameTe: string;
  priority: CallPriority;
  respondHours: number | null;
  resolveHours: number;
  skill: string;
  onSite: boolean;
  firstSteps: string | null;
  /** Several of these together point to one problem in the area. */
  areaWide: boolean;
  /** Other kinds of call it explains, for example a burst main and no water. */
  brings: string[];
  isActive: boolean;
}

export interface WaterCrew {
  id: string;
  name: string;
  leadUsername: string;
  leadName: string;
  members: string[];
  skills: string[];
  wardIds: string[];
  wardNumbers: number[];
  weekdays: number[];
  startsAt: string;
  endsAt: string;
  isActive: boolean;
  onDuty: boolean;
  openJobs: number;
}

export interface WaterCrewOptions {
  skills: { code: string; en: string; te?: string }[];
  people: { username: string; name: string }[];
}

/** One problem behind many calls (SRS WTR-FR-030). */
export interface WaterIncident {
  incidentNo: string;
  callCode: string;
  callNameEn: string;
  callNameTe: string | null;
  alsoExplains: string[];
  title: string;
  wardIds: string[];
  wards: { wardNumber: number; wardName: string }[];
  areas?: AreaBrief[];
  /** The failed water sample that opened it. */
  sampleNo?: string | null;
  status: 'OPEN' | 'CLOSED';
  startedAt: string;
  etaAt: string;
  etaPassed: boolean;
  restoredAt: string | null;
  minutes: number;
  cause: string | null;
  closingNote: string | null;
  photoRef: string | null;
  raisedBy: string;
  closedBy: string | null;
  calls: number;
  openCalls: number;
  updates?: { kind: 'RAISED' | 'UPDATE' | 'CLOSED'; note: string | null; etaAt: string | null; told: number; by: string; at: string }[];
  callList?: { complaintNo: string; status: string; address: string | null; ticketNo: string | null; createdAt: string }[];
  firstEtaAt?: string | null;
  withinFirstEta?: boolean | null;
}

/** Several calls of one kind from one ward: most likely one problem. */
export interface WaterIncidentHint {
  /** The DMA all the calls came from, when they share one. */
  dma?: AreaBrief | null;
  wardId: string;
  wardNumber: number;
  wardName: string;
  callCode: string;
  callNameEn: string;
  calls: number;
  firstAt: string;
  complaintNos: string[];
}

/** An open problem in an area, as people outside Water see it. */
export interface AreaIncident {
  ref: string;
  kindEn: string;
  kindTe: string | null;
  title: string;
  wards: { wardNumber: number; wardName: string }[];
  startedAt: string;
  etaAt: string;
  etaPassed: boolean;
}

export interface WaterOrder {
  id: string;
  orderNo: string;
  orderType: 'NOTICE' | 'DISCONNECTION' | 'RECONNECTION';
  status: string;
  consumerNo: string;
  consumerName: string;
  address: string;
  latitude?: number;
  longitude?: number;
  wardNumber?: number;
  wardName?: string;
  duesAtIssue?: number;
  noticeUntil?: string;
  slaDueAt?: string;
  slaBreached: boolean;
  executedAt?: string;
  executedBy?: string;
  remark?: string;
  createdAt: string;
}

export interface OfflineReading {
  clientRef: string;
  consumerNo: string;
  consumerName: string;
  readingValue: number | null;
  noReadingReason: string | null;
  readingAt: string;
  latitude: number | null;
  longitude: number | null;
  photoDataUrl: string | null;
  photoRef: string | null;
  lastError?: string;
}
