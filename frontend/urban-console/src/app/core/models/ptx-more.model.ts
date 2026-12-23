/** Module 1 (PTX): show-cause notices, disputes, concessions, part-uses, road facts and the other records kept beside a property. */

/** What every one of these lists shows about where a record belongs. */
export interface OnProperty {
  upin: string | null;
  address: string | null;
  wardNumber: number | null;
}

export interface PtxEvent {
  action: string;
  remark: string | null;
  actor: string;
  at: string;
}

export type ShowCausePurpose = 'UNDER_DECLARATION' | 'BACK_ASSESSMENT' | 'SETBACK_PENALTY' | 'RAINWATER_PENALTY' | 'RECOVERY';
export type ShowCauseAction = 'ISSUE' | 'CANCEL' | 'SET_HEARING' | 'RECORD_HEARING' | 'REPLY' | 'DECIDE';
export type ShowCauseOutcome = 'CONFIRMED' | 'REDUCED' | 'DROPPED';

export interface ShowCause extends OnProperty {
  caseNo: string;
  purpose: ShowCausePurpose;
  purposeName: string;
  purposeNameTe: string;
  stage: string | null;
  wardName: string | null;
  refNo: string | null;
  grounds: string;
  proposed: string;
  proposedAmount: number | null;
  status: 'DRAFT' | 'ISSUED' | 'REPLIED' | 'HEARING' | 'HEARD' | 'DECIDED' | 'CANCELLED';
  statusText: string;
  actions: ShowCauseAction[];
  replyDays: number;
  noticeNo: string | null;
  issuedAt: string | null;
  issuedBy?: string | null;
  serviceStatus: string | null;
  servedAt: string | null;
  notServedReason: string | null;
  replyUntil: string | null;
  replyText: string | null;
  replyDocuments: string[];
  repliedAt: string | null;
  repliedBy?: string | null;
  hearingAt: string | null;
  hearingPlace: string | null;
  hearingNote?: string | null;
  attended: boolean | null;
  heardAt: string | null;
  outcome: ShowCauseOutcome | null;
  outcomes: ShowCauseOutcome[];
  orderNo: string | null;
  orderText: string | null;
  finalAmount: number | null;
  decidedAt: string | null;
  decidedBy?: string | null;
  appliesFrom: string | null;
  endedOn: string | null;
  warning: string | null;
  createdAt: string;
  createdBy?: string;
  ownerNames?: string[];
  timeline?: PtxEvent[];
  /** What the decision changed, in the answer to it. */
  effect?: string;
}

export interface ShowCauseSummary {
  toSend: number;
  waiting: number;
  replied: number;
  hearing: number;
  toDecide: number;
  decided: number;
  open: number;
}

export type DisputeKind = 'OBJECTION' | 'REVISION_PETITION' | 'APPEAL' | 'COURT_CASE';
export type DisputeOutcome = 'ALLOWED' | 'PARTLY_ALLOWED' | 'REJECTED' | 'SETTLED' | 'WITHDRAWN';

export interface Dispute extends OnProperty {
  disputeNo: string;
  kind: DisputeKind;
  kindName: string;
  refNo: string | null;
  applicationNo: string | null;
  subject: string;
  authority: string;
  externalNo: string | null;
  heldAmount: number;
  heldNote: string | null;
  stayActive: boolean;
  stayOrderNo: string | null;
  stayFrom: string | null;
  stayUntil: string | null;
  stayLiftedOn: string | null;
  nextHearingOn: string | null;
  status: 'OPEN' | 'CLOSED';
  outcome: DisputeOutcome | null;
  orderNo: string | null;
  orderNote: string | null;
  openedBy: string;
  openedAt: string;
  closedBy: string | null;
  closedAt: string | null;
  ownerNames?: string[];
  totalDue?: number;
  recoverable?: number;
  canManage?: boolean;
  effectiveFrom?: string | null;
  timeline?: PtxEvent[];
  result?: { assessmentNo: string; annualTax: number; effectiveFrom: string } | null;
}

export interface DisputeSummary {
  open: number;
  courtCases: number;
  held: number;
  stays: number;
  hearingsSoon: number;
}

export interface Concession extends OnProperty {
  concessionNo: string;
  kind: 'CONCESSION' | 'SCHEME' | 'EXEMPTION';
  kindName: string;
  name: string;
  percent: number;
  validFrom: string;
  validTo: string | null;
  appliesFrom: string;
  daysLeft: number | null;
  documentRef: string;
  schemeRef: string | null;
  note: string | null;
  status: 'ACTIVE' | 'ENDED' | 'EXPIRED';
  stateText: string;
  createdBy: string;
  createdAt: string;
  endedAt: string | null;
  endReason: string | null;
  assessmentNo?: string | null;
}

export interface Rainwater extends OnProperty {
  id: string;
  status: 'CERTIFIED' | 'MISSING';
  statusText: string;
  certificateNo: string | null;
  validTo: string | null;
  source: string;
  note: string | null;
  appliesFrom: string | null;
  recordedBy: string;
  recordedAt: string;
  assessmentNo?: string | null;
  showCauseNo?: string | null;
}

export interface Segment extends OnProperty {
  segmentNo: string;
  kind: 'PART' | 'ROOFTOP';
  floorNo: number;
  areaSqft: number;
  usageCode: string;
  rooftopType: string | null;
  accommodation: boolean;
  occupancy: 'OWNER' | 'TENANT';
  occupant: string;
  licenceNo: string | null;
  startOn: string;
  endOn: string | null;
  status: 'ACTIVE' | 'ENDED';
  endReason: string | null;
  annualTax: number | null;
  createdAt: string;
}

export interface AccommodationKind {
  code: string;
  name: string;
  nameTe: string;
}

export interface Accommodation extends OnProperty {
  declarationNo: string;
  kind: string;
  kindName: string;
  rooms: number;
  beds: number;
  floorNo: number;
  areaSqft: number;
  startedOn: string;
  note: string | null;
  status: 'SUBMITTED' | 'ACCEPTED' | 'REJECTED' | 'ENDED';
  declaredAt: string;
  decidedAt: string | null;
  decisionNote: string | null;
}

/** Something that suggests a property is used for guests or trade while its tax says otherwise. */
export interface UseCheck extends OnProperty {
  kind: 'LISTING' | 'LICENCE' | 'NO_LICENCE';
  title: string;
  text: string;
  listingId: string | null;
}

export interface LicenceOnHome extends OnProperty {
  licenceNo: string;
  trade: string;
  ownerName: string;
  areaSqft: number | null;
  validTo: string | null;
}

export interface OccupancyCertificate {
  id: string;
  ocNo: string;
  permitNo: string;
  projectName: string | null;
  wardId: string | null;
  wardNumber: number | null;
  wardName: string | null;
  address: string | null;
  buildingUse: string | null;
  plotSqyd: number;
  builtupSqft: number;
  floors: number | null;
  ownerName: string | null;
  status: 'WAITING' | 'OPENED' | 'NEEDS_DETAILS' | 'CLOSED';
  message: string | null;
  applicationNo: string | null;
  upin: string | null;
  receivedAt: string;
}

export interface RoadFact extends OnProperty {
  roadName: string | null;
  widthFt: number;
  roadClass: string | null;
  corner: boolean;
  secondRoad: string | null;
  frontageFt: number | null;
  mainRoadM: number | null;
  approximate: boolean;
  source: 'MAP' | 'OFFICER';
  reason: string | null;
  photo: string | null;
  state: 'IN_USE' | 'PROPOSED' | 'REPLACED';
  appliesFrom: string | null;
  recordedBy: string;
  recordedAt: string;
  registerClass: string | null;
  usedWidthFt: number | null;
  usedCorner: boolean | null;
}

export interface PlanningReferral extends OnProperty {
  referralNo: string;
  approvedFt: number;
  measuredFt: number;
  shortfallFt: number;
  note: string;
  status: 'SENT' | 'ANSWERED' | string;
  answer: string | null;
  answerText: string | null;
  answerRef: string | null;
  answerNote: string | null;
  sentBy: string;
  sentAt: string;
  answeredBy: string | null;
  answeredAt: string | null;
  assessmentNo?: string | null;
}

export interface Surrender extends OnProperty {
  surrenderNo: string;
  roadName: string;
  areaSqyd: number;
  siteBeforeSqyd: number;
  siteAfterSqyd: number;
  surrenderedOn: string;
  compensation: string;
  compensationText: string;
  referenceNo: string | null;
  documents: string[];
  assessmentNo: string | null;
  recordedBy: string;
  recordedAt: string;
}

export interface ParcelUnit {
  unitCode: string;
  upin: string;
  stateNumber: string | null;
  oldAssessmentNo: string | null;
  address: string;
  status: string;
  complexName: string | null;
  unitNo: string | null;
  landShareSqyd: number | null;
}

export interface Parcel {
  parcelNo: string;
  provisional: boolean;
  status: 'ACTIVE' | 'RETIRED' | string;
  wardNumber: number | null;
  wardName: string | null;
  createdAt: string;
  ulpinSetBy: string | null;
  ulpinSetAt: string | null;
  ulpinSource: string | null;
  units: ParcelUnit[];
}

export interface BuilderUnit {
  unitNo: string;
  floorNo: number;
  usageCode: string;
  constructionCode: string;
  builtupSqft: number;
  commonShareSqft: number;
  landShareSqyd: number;
  sharePercent: number;
  status: 'UNSOLD' | 'SOLD';
  upin: string | null;
  deedNo: string | null;
  deedDate: string | null;
}

export interface BuilderProject extends OnProperty {
  projectNo: string;
  name: string;
  shareRule: 'BY_AREA' | 'EQUAL';
  landSqyd: number;
  commonSqft: number;
  status: 'OPEN' | 'CLOSED';
  createdAt: string;
  units: number;
  sold: number;
  unitList?: BuilderUnit[];
}

export interface CutoverFigures {
  assessments: number;
  annualDemand: number;
  arrears: number;
  collection: number;
}

export interface CutoverCheck {
  checkNo: string;
  source: string;
  asOf: string;
  wards: number;
  differences: number;
  status: 'OPEN' | 'SIGNED_OFF';
  createdBy: string;
  createdAt: string;
  signedBy: string | null;
  signedAt: string | null;
  signNote: string | null;
  rows?: { wardNumber: number; wardName: string; source: CutoverFigures; loaded: CutoverFigures; differs: (keyof CutoverFigures)[] }[];
  totals?: { source: CutoverFigures; loaded: CutoverFigures };
  canSign?: boolean;
}

export interface RevisionPreview {
  rateTableVersion: number;
  status: string;
  effectiveFrom: string;
  limits: { [name: string]: any } | null;
  wards: { wardNumber: number; wardName: string; properties: number; now: number; after: number; limited: number }[];
  properties: number;
  limited: number;
  now: number;
  after: number;
  largest: { upin: string; address: string; wardNumber: number; now: number; after: number; change: number; limited: boolean }[];
  problems: { upin: string; reason: string }[];
  problemCount: number;
}

export interface PropertyIdentity {
  unitCode: string | null;
  parcelNo: string | null;
  provisional: boolean;
  parcelStatus: string | null;
  buildingName: string | null;
  stateNumber: string | null;
  oldAssessmentNo: string | null;
  landShareSqyd: number | null;
  landSharePercent: number | null;
  earlierNumbers: { kind: string; number: string; note: string | null }[];
}

export interface SplitPreview {
  upin: string;
  recordAreaSqyd: number;
  drawnAreaSqyd: number;
  /** The outline is a sample or a rough drawing, not surveyed. */
  approximate: boolean;
  outline: any;
  parts: { outline: any; areaSqyd: number; drawnSqyd: number }[];
}

export interface MergePreview {
  outline: any | null;
  touching: boolean;
  areaSqyd: number;
  approximate: boolean;
  /** Property numbers with no outline on the map. */
  missing: string[];
}
