/** Module 3 (GRV) - Citizen Service Desk & Grievance: the shapes the API returns (backend app/api/v1/grv). */

export type GrvStatus = 'OPEN' | 'ASSIGNED' | 'IN_PROGRESS' | 'REOPENED' | 'RESOLVED' | 'CLOSED' | 'REJECTED' | 'MERGED';
export type GrvPriority = 'NORMAL' | 'HIGH' | 'URGENT';

export interface GrvPerson {
  username: string;
  name: string;
  isOfficer?: boolean;
}

export interface GrvCategory {
  code: string;
  departmentCode: string;
  nameEn: string;
  nameTe: string | null;
  slaHours: number;
  defaultPriority: GrvPriority;
  keywords: string[];
  icon: string | null;
  isActive: boolean;
  requestType: GrvRequestType;
  moduleCode: string | null;
  /** Those in use. */
  subcategories: GrvSubcategory[];
}

export type GrvRequestType = 'COMPLAINT' | 'SERVICE_REQUEST' | 'INFORMATION' | 'SUGGESTION';

/** A closer description under a kind of complaint (SRS GRV-FR-009). Null request type or time limit: the kind's own. */
export interface GrvSubcategory {
  code: string;
  nameEn: string;
  nameTe: string | null;
  requestType: GrvRequestType | null;
  slaHours: number | null;
  keywords: string[];
  isActive: boolean;
}

/** One kind of complaint with all its rules, as the grievance cell keeps them. */
export interface GrvKind extends GrvCategory {
  departmentEn: string;
  departmentTe: string | null;
  moduleName: string | null;
  /** Proved by photos taken at the place. */
  onSite: boolean;
  /** Its own chain; empty when the department's is used. */
  escalation: string[];
  ownEscalation: boolean;
  movesUpTo: string[];
}

/** A day a senior officer hears people in person (SRS GRV-FR-003). */
export interface GrvGrievanceDay {
  id: string;
  heldOn: string;
  startsAt: string;
  place: string;
  presiding: string;
  presidingName: string;
  seats: number;
  minutesEach: number;
  note: string | null;
  booked: number;
  left: number;
  cancelled: boolean;
  cancelReason: string | null;
  past: boolean;
}

/** A complaint that came on paper. The citizen gets only the first part. */
export interface GrvPetition {
  petitionNo: string;
  letterDate: string | null;
  hearing: 'HEARD' | 'ABSENT' | null;
  heardAt: string | null;
  direction: string | null;
  day: { id: string; heldOn: string; place: string; time: string; token: number; presidingName: string } | null;
  letterRef?: string;
  heardByName?: string | null;
  reportStatus?: 'DUE' | 'SUBMITTED' | 'RETURNED' | 'ACCEPTED' | null;
  reportDue?: string | null;
  reportLate?: boolean;
  reports?: { report: string; fileRef: string | null; byName: string; at: string; result: string | null; note: string | null; reviewedByName: string | null; reviewedAt: string | null }[];
  can?: { schedule: boolean; hear: boolean; ask: boolean; report: boolean; review: boolean };
}

export interface GrvPetitionTicket extends GrvTicket {
  petition: GrvPetition;
}

/** A councillor, MLA, MP... who sends people's complaints to the city (SRS GRV-FR-008). */
export interface GrvRepresentative {
  id: string;
  name: string;
  office: string;
  officeText: string;
  area: string | null;
  wardId: string | null;
  wardNumber: number | null;
  address: string | null;
  mobile: string | null;
  email: string | null;
  isActive: boolean;
  title: string;
  open: number;
  late: number;
  all: number;
  lastLetterAt: string | null;
  letterDueAt: string | null;
  letterDue: boolean;
}

export interface GrvReferral {
  representativeId: string;
  name: string;
  office: string;
  officeText: string;
  title: string;
  letterNo: string | null;
  letterDate: string | null;
  letterRef: string | null;
  at: string;
}

export interface GrvReferredTicket extends GrvTicket {
  referral: GrvReferral;
}

/** The status letter to a representative: a draft while letterNo is null. */
export interface GrvStatusLetter {
  letterNo: string | null;
  issuedAt: string | null;
  issuedByName: string | null;
  note: string | null;
  sentBy: string | null;
  to: { name: string; office: string; area: string | null; address: string | null };
  since: string | null;
  open: number;
  late: number;
  done: number;
  lines: { ticketNo: string; about: string; place: string; receivedAt: string; letterNo: string | null; letterDate: string | null; department: string; open: boolean; late: boolean; state: string }[];
}

export interface GrvSentLetter {
  letterNo: string;
  name: string;
  issuedAt: string;
  sentBy: string;
  open: number;
  done: number;
}

/** A sort of thing that carries a QR code (SRS GRV-FR-007). */
export interface GrvAssetType {
  code: string;
  prefix: string;
  nameEn: string;
  nameTe: string | null;
  icon: string | null;
  categoryCodes: string[];
  isActive: boolean;
}

export interface GrvAsset {
  id: string;
  code: string;
  name: string;
  typeCode: string;
  typeEn: string;
  typeTe: string | null;
  icon: string | null;
  wardId: string;
  wardNumber: number | null;
  wardName: string | null;
  address: string | null;
  latitude: number | null;
  longitude: number | null;
  isActive: boolean;
  openComplaints: number;
  allComplaints: number;
}

/** What a scanned code stands for, with what can be reported about it and what is already known. */
export interface GrvScan extends GrvAsset {
  categoryCodes: string[];
  known: { ticketNo: string; status: string; categoryCode: string; categoryEn: string; categoryTe: string | null; createdAt: string; slaDueAt: string }[];
}

export interface GrvModule {
  code: string;
  name: string;
}

export interface GrvDepartment {
  code: string;
  nameEn: string;
  nameTe: string | null;
  isActive: boolean;
  categories: GrvCategory[];
  /** Staff only. */
  officer?: GrvPerson | null;
  field?: GrvPerson[];
  wardAssignees?: { [wardNumber: string]: GrvPerson | null };
  escalation?: GrvPerson[];
}

export interface GrvWard {
  wardId: string;
  wardNumber: number;
  wardName: string;
  zoneId: string | null;
  zoneName: string | null;
}

export interface GrvAccess {
  username: string;
  name: string;
  roles: string[];
  tenantId: string;
  permissions: string[];
  officerOf: string[];
  fieldOf: string[];
  cityWide: boolean;
  isCitizen: boolean;
  departments: GrvDepartment[];
  wards: GrvWard[];
  channels: string[];
  reopenDays: number;
  extension: { maxHours: number; maxCount: number };
  petition: { reportDays: number; seats: number; minutesEach: number };
}

export interface GrvTicket {
  petition?: GrvPetition | null;
  id: string;
  ticketNo: string;
  channel: string;
  categoryCode: string;
  categoryEn: string;
  categoryTe: string | null;
  departmentCode: string;
  departmentEn: string;
  departmentTe: string | null;
  subcategoryCode: string | null;
  subcategoryEn: string | null;
  subcategoryTe: string | null;
  requestType: GrvRequestType;
  /** The module that owns this kind of work. */
  moduleCode: string | null;
  moduleName: string | null;
  /** The module working on it, once handed over (SRS GRV-FR-011). */
  handoff: GrvHandoff | null;
  /** The thing whose QR code was scanned. */
  assetCode: string | null;
  assetName: string | null;
  description: string;
  complainantName: string | null;
  mobileVerified: boolean;
  identityMethod: string;
  wardId: string | null;
  wardNumber: number | null;
  wardName: string | null;
  zoneName: string | null;
  address: string | null;
  landmark: string | null;
  latitude: number | null;
  longitude: number | null;
  photoRef: string | null;
  priority: GrvPriority;
  isVip: boolean;
  status: GrvStatus;
  assignedToName: string | null;
  slaHours: number;
  slaDueAt: string;
  late: boolean;
  hoursLeft: number | null;
  escalationLevel: number;
  extensionHours: number;
  resolutionRemark: string | null;
  resolutionPhotoRef: string | null;
  resolvedAt: string | null;
  resolvedWithinSla: boolean | null;
  closedAt: string | null;
  closeReason: string | null;
  reopenCount: number;
  /** The citizen's answer once it is fixed. */
  happiness: GrvHappiness | null;
  feedback: string | null;
  auditStatus: string | null;
  mergedInto: string | null;
  createdAt: string;
  canRate: boolean;
  /** Reopened as often as the rules flag. */
  reopenedOften: boolean;
  canReopen: boolean;
  // staff only
  mobileMasked?: string | null;
  email?: string | null;
  vipReference?: string | null;
  wardSource?: string | null;
  assignedTo?: string | null;
  assignedAt?: string | null;
  escalatedTo?: string | null;
  escalatedToName?: string | null;
  resolvedBy?: string | null;
  resolvedByName?: string | null;
  auditRemark?: string | null;
  auditedBy?: string | null;
  possibleDuplicateOf?: string | null;
  autoClassified?: boolean;
  citizenUsername?: string | null;
  createdBy?: string | null;
  /** Only on the reply to a new complaint. */
  possibleDuplicates?: { ticketNo: string; status: string; distanceM: number | null; createdAt: string }[];
}

export interface GrvHandoff {
  moduleCode: string;
  moduleName: string;
  /** The complaint's number in that module. */
  ref: string | null;
  status: 'NEEDS_NUMBER' | 'WITH_MODULE' | 'DONE' | 'RETURNED';
  incidentNo: string | null;
  // staff only
  subjectNo?: string | null;
  note?: string | null;
  handedAt?: string | null;
  /** What that module goes by: "consumer number", "property number". */
  numberName?: string | null;
}

/** A module complaints can be handed to, and what it calls the work. */
export interface GrvHandoffModule {
  code: string;
  name: string;
  on: boolean;
  work: { code: string; nameEn: string; nameTe: string | null }[];
}

export interface GrvHandoffRule {
  subcategoryCode: string | null;
  subcategoryEn: string | null;
  moduleCode: string;
  moduleName: string;
  workCode: string;
  workName: string;
}

export interface GrvHandoffRules {
  categoryCode: string;
  nameEn: string;
  nameTe: string | null;
  rules: GrvHandoffRule[];
}

/** A problem a module has declared for an area. */
export interface GrvAreaIncident {
  module: string;
  ref: string;
  kindEn: string;
  kindTe: string | null;
  title: string;
  wards: { wardNumber: number; wardName: string }[];
  startedAt: string;
  etaAt: string;
  etaPassed: boolean;
}

export interface GrvEvent {
  action: string;
  remark: string | null;
  fromStatus: string | null;
  toStatus: string | null;
  at: string;
  internal: boolean;
  actor: string | null;
  actorName: string | null;
}

export interface GrvExtension {
  id: string;
  ticketNo?: string;
  categoryCode?: string;
  departmentCode?: string;
  description?: string;
  slaDueAt?: string;
  hours: number;
  reason: string;
  status: 'PENDING' | 'APPROVED' | 'REJECTED';
  requestedBy: string;
  requestedByName?: string;
  requestedAt: string;
  decidedBy: string | null;
  decidedAt: string | null;
  decisionRemark: string | null;
}

/** What this person may do to the ticket now (the server decides; the screen only shows these). */
export interface GrvAbilities {
  handOver?: boolean;
  assign: boolean;
  start: boolean;
  resolve: boolean;
  transfer: boolean;
  setTopic: boolean;
  priority: boolean;
  reject: boolean;
  merge: boolean;
  note: boolean;
  /** Correct where the problem is (the officer or the grievance cell). */
  setPlace: boolean;
  requestExtension: boolean;
  decideExtension: boolean;
  audit: boolean;
  reopenAsStaff: boolean;
  rate: boolean;
  reopen: boolean;
}

/** One officer, ward or kind of complaint in the quality scores. The score counts the random sample only. */
export interface GrvScore {
  key: string;
  nameEn: string;
  nameTe: string | null;
  note: string | null;
  fixed: number;
  sampleChecked: number;
  samplePassed: number;
  otherChecked: number;
  otherPassed: number;
  score: number | null;
  reopened: number;
  /** Comes back as often as the rules flag. */
  flagged: boolean;
}

export interface GrvQuality {
  days: number;
  latest: { month: string; population: number; picked: number; checked: number; drawnAt: string } | null;
  due: number;
  score: number | null;
  sampleChecked: number;
  checked: number;
  failed: number;
  byCall: number;
  byVisit: number;
  noAnswer: number;
}

/** The three-level happiness scale (SRS GRV-FR-017). */
export type GrvHappiness = 'HAPPY' | 'NEUTRAL' | 'UNHAPPY';

/** A photo from before or after the work, with when it was taken; staff also see where, how far off and by whom. */
export interface GrvEvidence {
  stage: 'BEFORE' | 'AFTER';
  /** 0 for the first time it was worked on, 1 after the first reopening, and so on. */
  round: number;
  photoRef: string;
  takenAt: string;
  latitude?: number | null;
  longitude?: number | null;
  distanceM?: number | null;
  addedAt?: string;
  addedByName?: string;
}

/** The state's services guarantee law on one complaint; null where no law covers it. Penalty and status are for staff only. */
export interface GrvTicketGuarantee {
  law: string;
  dueAt: string;
  late: boolean;
  daysLate: number;
  status?: GrvGuaranteeStatus;
  penalty?: number;
  decidedAmount?: number | null;
  reason?: string | null;
}

export type GrvGuaranteeStatus = 'RUNNING' | 'TO_DECIDE' | 'IMPOSED' | 'WAIVED' | 'WITHDRAWN';

export interface GrvGuaranteeLaw {
  inForce: boolean;
  law: string;
  fromDate: string;
}

export interface GrvGuaranteeSummary {
  law: GrvGuaranteeLaw;
  services: number;
  running: number;
  runningPenalty: number;
  toDecide: number;
  toDecidePenalty: number;
  imposed: number;
  imposedAmount: number;
  waived: number;
}

export interface GrvGuaranteeService {
  categoryCode: string;
  nameEn: string;
  nameTe: string;
  departmentEn: string;
  slaHours: number;
  covered: boolean;
  days: number | null;
  penaltyPerDay: number | null;
  penaltyMax: number | null;
}

export interface GrvGuaranteeCase {
  id: string;
  ticketNo: string;
  categoryEn: string;
  categoryTe: string | null;
  departmentEn: string;
  address: string | null;
  officerName: string | null;
  startedAt: string;
  dueAt: string;
  finishedAt: string | null;
  daysLate: number;
  penaltyPerDay: number;
  penaltyMax: number;
  penalty: number;
  status: GrvGuaranteeStatus;
  decidedAmount: number | null;
  reason: string | null;
  orderRef: string | null;
  decidedAt: string | null;
  decidedByName: string | null;
  canDecide: boolean;
}

export interface GrvTicketDetail extends GrvTicket {
  /** Which representative sent it, with their letter (staff only). */
  referral?: GrvReferral | null;
  canRefer?: boolean;
  canPetition?: boolean;
  guarantee?: GrvTicketGuarantee | null;
  timeline: GrvEvent[];
  evidence: GrvEvidence[];
  /** Only for the person checking the work, while the check is due: the number to ring. */
  checkMobile?: string | null;
  /** Staff only: what proof this complaint needs. `onSite` is false for the kinds settled at a desk. */
  proof?: { onSite: boolean; needsBefore: boolean; radiusM: number; wardLatitude: number | null; wardLongitude: number | null };
  extensions?: GrvExtension[];
  joined?: { ticketNo: string; complainantName: string | null; createdAt: string }[];
  similar?: { ticketNo: string; status: string; distanceM: number | null; createdAt: string; description: string }[];
  /** Problems known in the area that may explain it. */
  areaIncidents?: GrvAreaIncident[];
  team?: GrvPerson[];
  can: GrvAbilities;
}

export interface GrvSimilar {
  ticketNo: string;
  status: string;
  distanceM: number | null;
  createdAt: string;
  address: string | null;
  wardNumber: number | null;
  slaDueAt: string;
}

export interface GrvWorkCount {
  count: number;
  late: number;
}

export type GrvWork = { [key: string]: GrvWorkCount };

export interface GrvDashboard {
  days: number;
  scope: 'city' | 'department';
  figures: {
    open: number;
    late: number;
    received: number;
    resolved: number;
    withinLimitPct: number | null;
    ratedCount: number;
    happyPct: number | null;
    unhappyPct: number | null;
    /** Closed because the citizen did not answer in time. */
    noFeedback: number;
    avgHoursToFix: number | null;
    reopened: number;
    vipOpen: number;
    escalated: number;
  };
  departments: {
    code: string; nameEn: string; nameTe: string | null; open: number; late: number; received: number; resolved: number;
    withinLimitPct: number | null; happyPct: number | null; avgHoursToFix: number | null;
  }[];
  wards: {
    wardId: string; wardNumber: number; wardName: string; zoneName: string | null; received: number; open: number; late: number;
    latitude: number | null; longitude: number | null;
  }[];
  categories: { code: string; nameEn: string; nameTe: string | null; departmentCode: string | null; received: number; open: number }[];
  channels: { channel: string; count: number }[];
  trend: { date: string; received: number; resolved: number }[];
  ratings: { level: GrvHappiness; count: number }[];
}

export interface GrvSetting {
  key: string;
  value: any;
  description: string;
}

export interface GrvMessage {
  id: string;
  channel: string;
  recipient: string;
  template: string;
  ticketNo: string | null;
  messageEn: string;
  messageTe: string | null;
  status: string;
  createdAt: string;
}

// ---- Right to Information (GRV-G20..G26) ----
export type RtiStatus = 'FEE_DUE' | 'WITH_PIO' | 'COPY_FEE_DUE' | 'REPLIED' | 'TRANSFERRED';
export type RtiDecision = 'GRANTED' | 'PARTLY' | 'REFUSED';
export type RtiAppealDecision = 'ALLOWED' | 'PARTLY' | 'DISMISSED';

export interface RtiDocument {
  ref: string;
  name: string;
}

export interface RtiApplication {
  id: string;
  rtiNo: string;
  channel: string;
  applicantName: string;
  address: string;
  mobileMasked: string | null;
  email: string | null;
  subject: string;
  information: string;
  lifeLiberty: boolean;
  isBpl: boolean;
  status: RtiStatus;
  unitCode: string | null;
  unitEn: string | null;
  unitTe: string | null;
  pioName: string | null;
  appellateName: string | null;
  feeAmount: number;
  feeStatus: 'DUE' | 'PAID' | 'EXEMPT';
  feeMode: string | null;
  feeReference: string | null;
  feePaidAt: string | null;
  copyPages: number | null;
  copyFee: number | null;
  copyFeeStatus: 'DUE' | 'PAID' | 'EXEMPT' | null;
  copyFeeReference: string | null;
  receivedAt: string | null;
  dueAt: string | null;
  late: boolean;
  daysLeft: number | null;
  deemedRefusal: boolean;
  transferredTo: string | null;
  decision: RtiDecision | null;
  replyText: string | null;
  refusalGrounds: string[];
  documents: RtiDocument[];
  repliedAt: string | null;
  repliedInTime: boolean | null;
  createdAt: string;
  appealLevel: number;
  openAppealNo: string | null;
  portalRegistrationNo: string | null;
  // staff only
  bplCardNo?: string | null;
  bplProofRef?: string | null;
  pioUsername?: string | null;
  receivedByApio?: boolean;
  createdByName?: string | null;
  repliedByName?: string | null;
}

export interface RtiAppeal {
  id: string;
  appealNo: string;
  rtiNo: string;
  subject: string;
  applicantName: string;
  level: 1 | 2;
  grounds: string;
  delayReason: string | null;
  status: 'FILED' | 'HEARING' | 'DECIDED' | 'WITH_SIC';
  filedAt: string;
  dueAt: string | null;
  extended: boolean;
  late: boolean;
  hearingAt: string | null;
  decision: RtiAppealDecision | null;
  orderText: string | null;
  orderRef: string | null;
  decidedAt: string | null;
  authorityName: string | null;
  sicReference: string | null;
  sicStatus: string | null;
  unitCode: string | null;
  decidedByName?: string | null;
  filedByName?: string | null;
  can?: { hearing: boolean; extend: boolean; decide: boolean; sicUpdate: boolean; penalty: boolean };
}

export interface RtiEvent {
  action: string;
  remark: string | null;
  at: string;
  internal: boolean;
  by: string | null;
  appealId: string | null;
}

/** Someone else whose confidential information was asked for (Section 11). Staff only. */
export interface RtiThirdParty {
  id: string;
  name: string;
  address: string;
  mobileMasked: string | null;
  email: string | null;
  information: string;
  noticeAt: string;
  noticeLate: boolean;
  noticeByName: string;
  respondBy: string;
  waiting: boolean;
  response: 'AGREES' | 'OBJECTS' | null;
  responseText: string | null;
  respondedAt: string | null;
  outcome: 'GIVEN' | 'WITHHELD' | null;
  canRecord: boolean;
}
/** A penalty the Information Commission put on an officer (Section 20). */
export interface RtiPenalty {
  id: string;
  appealNo: string;
  rtiNo: string;
  subject: string;
  officerUsername: string;
  officerName: string;
  days: number | null;
  amount: number;
  disciplinary: boolean;
  orderRef: string;
  orderDate: string;
  reason: string;
  status: 'IMPOSED' | 'RECOVERED' | 'STAYED' | 'SET_ASIDE';
  statusDate: string | null;
  statusRef: string | null;
  recordedByName: string;
  recordedAt: string;
  canUpdate: boolean;
}
export interface RtiPenaltyChoices {
  officers: { username: string; name: string }[];
  perDay: number;
  maximum: number;
}
/** What a PIO asked a department for, and what it answered. Never says who applied. */
export interface RtiInput {
  id: string;
  rtiNo: string;
  subject: string;
  departmentCode: string;
  departmentEn: string;
  departmentTe: string | null;
  askedToName: string;
  askedByName: string;
  question: string;
  askedAt: string;
  dueAt: string;
  status: 'ASKED' | 'ANSWERED' | 'NOT_HELD' | 'CLOSED';
  late: boolean;
  answer: string | null;
  documents: RtiDocument[];
  answeredAt: string | null;
  answeredByName: string | null;
  answeredLate: boolean;
  canAnswer: boolean;
}
export interface RtiInputDepartment {
  code: string;
  nameEn: string;
  nameTe: string;
  officerName: string;
}
export interface RtiAbilities {
  askDepartment: boolean;
  thirdParty: boolean;
  pay: boolean;
  recordFee: boolean;
  route: boolean;
  transferOut: boolean;
  askCopyFee: boolean;
  reply: boolean;
  note: boolean;
  firstAppeal: boolean;
  firstAppealLate: boolean;
  secondAppeal: boolean;
  secondAppealLate: boolean;
}

export interface RtiApplicationDetail extends RtiApplication {
  appeals: RtiAppeal[];
  timeline: RtiEvent[];
  thirdParties?: RtiThirdParty[];
  inputs?: RtiInput[];
  penalties?: RtiPenalty[];
  can: RtiAbilities;
}

export interface RtiUnit {
  code: string;
  nameEn: string;
  nameTe: string | null;
  subjectsEn: string | null;
  isActive: boolean;
  pioName: string | null;
  appellateName: string | null;
  // staff only
  pio?: GrvPerson | null;
  apio?: GrvPerson[];
  appellate?: GrvPerson | null;
  keywords?: string[];
}

export interface RtiGround {
  code: string;
  en: string;
}

export interface RtiSetup {
  units: RtiUnit[];
  fees: { application: number; perPage: number; bplExempt: boolean };
  time: { [key: string]: number };
  refusalGrounds: RtiGround[];
  secondAppeal: { commission: string; linked: boolean };
  pioOf: string[];
  apioOf: string[];
  appellateOf: string[];
}

export interface RtiDisclosure {
  id: string;
  clause: string;
  titleEn: string;
  titleTe: string | null;
  unitCode: string | null;
  unitEn: string | null;
  unitTe: string | null;
  summary: string | null;
  documentRef: string | null;
  link: string | null;
  updatedAt: string | null;
  reviewDueAt: string | null;
  reviewDue: boolean;
  published?: boolean;
  updatedByName?: string | null;
}

/** A quarterly or annual RTI return (Section 25). */
export interface RtiReturn {
  period: string;
  kind: 'QUARTER' | 'YEAR';
  label: string;
  from: string;
  to: string;
  status: 'RUNNING' | 'TO_FILE' | 'FILED';
  dueOn: string;
  late: boolean;
  filedOn: string | null;
  reference: string | null;
  remarks: string | null;
  filedByName: string | null;
}
export interface RtiReturnCounts {
  opening: number; received: number; transferred: number; granted: number; partly: number; refused: number; late: number; closing: number;
}
interface RtiReturnAppeals { opening: number; received: number; allowed: number; partly: number; dismissed: number; closing: number }
export interface RtiReturnFigures {
  applications: RtiReturnCounts & { deemedRefusals: number; lifeLiberty: number; bpl: number; thirdPartyNotices: number };
  grounds: { code: string; count: number }[];
  appeals: { first: RtiReturnAppeals; second: RtiReturnAppeals };
  charges: { application: number; copies: number };
  penalties: { count: number; amount: number; recovered: number; disciplinary: number };
  units: (RtiReturnCounts & { code: string; nameEn: string; nameTe: string | null })[];
}
export interface RtiReturnDetail extends RtiReturn {
  canFile: boolean;
  figures: RtiReturnFigures;
}

export interface RtiDashboard {
  days: number;
  scope: 'city' | 'units';
  figures: {
    received: number; pending: number; late: number; replied: number; inTimePct: number | null; feeDue: number; feesCollected: number;
    firstAppeals: number; secondAppeals: number; appealsOpen: number; transferred: number; lifeLiberty: number; bpl: number;
  };
  decisions: { decision: RtiDecision; count: number }[];
  appealOutcomes: { decision: RtiAppealDecision; count: number }[];
  units: { code: string; nameEn: string; nameTe: string | null; received: number; pending: number; late: number; replied: number; inTimePct: number | null; appeals: number }[];
  grounds: { code: string; count: number }[];
  trend: { date: string; received: number; replied: number }[];
  disclosures: { total: number; reviewDue: number };
}

/** One thing a person has with the city, read live from its module (SRS GRV-FR-025). */
export interface GrvThing {
  moduleCode: string;
  kind: 'DUES' | 'LICENCE' | 'APPLICATION' | 'COMPLAINT' | 'RTI';
  number: string;
  title: string;
  text: string;
  place: string | null;
  amountDue: number | null;
  dueOn: string | null;
  overdue: boolean;
  needsYou: boolean;
  finished: boolean;
  finishedAt: string | null;
  // staff only
  holder?: string | null;
  mobileMasked?: string | null;
}
export interface GrvMyThings {
  items: GrvThing[];
  total: number;
  skip: number;
  limit: number;
  totals: { open: number; finished: number; needsYou: number; amountDue: number };
}

/** A piece of the knowledge base (SRS GRV-FR-026). */
export interface GrvArticle {
  id: string;
  kind: 'FAQ' | 'GUIDE' | 'CHECKLIST';
  titleEn: string;
  titleTe: string | null;
  bodyEn: string;
  bodyTe: string | null;
  documents: { en: string; te: string | null }[];
  moduleCode: string | null;
  departmentCode: string | null;
  departmentEn: string | null;
  departmentTe: string | null;
  updatedAt: string;
  // the content team only
  keywords?: string[];
  published?: boolean;
  reviewDueAt?: string;
  reviewDue?: boolean;
  translated?: boolean;
  helpfulYes?: number;
  helpfulNo?: number;
  updatedByName?: string;
  mayChange?: boolean;
}
export interface GrvChatAnswer {
  id: string;
  kind: 'STATUS' | 'MINE' | 'ARTICLE' | 'REPORT' | 'NONE';
  language: 'en' | 'te';
  text: string;
  things?: GrvThing[];
  more?: number;
  article?: GrvArticle;
  also?: { id: string; titleEn: string; titleTe: string | null }[];
  categoryCode?: string;
  askPerson?: boolean;
  lookUp?: boolean;
}
export interface GrvUnanswered {
  id: string;
  text: string;
  language: 'en' | 'te';
  answerKind: GrvChatAnswer['kind'];
  article: string | null;
  at: string;
  dealtAt: string | null;
}

/** A citizen's suggestion and the city's answer (SRS GRV-FR-027). */
export type GrvSuggestionOutcome = 'ADOPTED' | 'CONSIDERED' | 'DECLINED';
export interface GrvSuggestion extends GrvTicket {
  reply: { outcome: GrvSuggestionOutcome; outcomeText: string; text: string; at: string; byName?: string } | null;
  mayReply: boolean;
}
export interface GrvSurveyQuestion {
  id: string;
  type: 'FACES' | 'CHOICE' | 'TEXT';
  en: string;
  te: string | null;
  options: { en: string; te: string | null }[];
}
export interface GrvSurvey {
  surveyNo: string;
  titleEn: string;
  titleTe: string | null;
  introEn: string | null;
  introTe: string | null;
  questions: GrvSurveyQuestion[];
  /** Empty: every ward. */
  wardIds: string[];
  targetPerWard: number;
  opensOn: string;
  closesOn: string;
  state: 'DRAFT' | 'SCHEDULED' | 'OPEN' | 'CLOSED';
  /** People at work only. */
  answers?: number;
  /** Citizens: they have answered it. */
  answered?: boolean;
}
export interface GrvSurveyResults extends GrvSurvey {
  answers: number;
  leastAnswers: number;
  score: number | null;
  shown: number;
  wards: { wardId: string; wardNumber: number | null; wardName: string | null; answers: number; score: number | null }[];
  results: (GrvSurveyQuestion & { counts: { key: GrvHappiness | number; count: number }[] })[];
  channels: Record<string, number>;
}
export interface GrvSurveyComment {
  text: string;
  wardNumber: number | null;
  wardName: string | null;
}

/** A place, or one thing, that the same complaint keeps coming from, and the work to stop it (SRS GRV-FR-028). */
export interface GrvHotspot {
  id: string;
  kind: 'PLACE' | 'ASSET';
  status: 'NEW' | 'ORDERED' | 'DONE' | 'DISMISSED' | 'QUIET';
  categoryCode: string;
  categoryEn: string;
  departmentCode: string;
  departmentEn: string;
  moduleCode: string | null;
  moduleName: string | null;
  assetName: string | null;
  assetCode: string | null;
  wardId: string | null;
  wardNumber: number | null;
  wardName: string | null;
  address: string | null;
  latitude: number | null;
  longitude: number | null;
  complaints: number;
  firstAt: string;
  lastAt: string;
  foundAt: string;
  settledAt: string | null;
  settledNote: string | null;
  settledByName: string | null;
  complaintsAfter: number | null;
  quietDays: number | null;
  /** Nothing until enough time has passed to tell. */
  worked: boolean | null;
  mayAct: boolean;
  order: {
    orderNo: string; work: string; dueOn: string; late: boolean; givenToName: string | null; orderedByName: string | null; orderedAt: string;
    doneNote: string | null; photoRef: string | null; doneByName: string | null; doneAt: string | null;
  } | null;
  /** On the one opened. */
  tickets?: GrvTicket[];
}

/** A payment or an application to ask the one question about (SRS GRV-FR-030). */
export interface GrvAsk {
  kind: 'PAYMENT' | 'APPLICATION';
  moduleCode: string;
  moduleName: string;
  reference: string;
  title: string;
  at: string;
}

/** A ward, department or service in the Citizen Happiness Index. */
export interface GrvIndexRow {
  key: string;
  name: string;
  answers: number;
  net: number;
  score: number;
}

export type GrvIndexPart = 'transaction' | 'quality' | 'perception';

export interface GrvHappinessIndex {
  month: string;
  label: string;
  running: boolean;
  lastMonth: string;
  score: number | null;
  change: number | null;
  parts: Record<GrvIndexPart, number | null>;
  weights: Record<GrvIndexPart, number>;
  net: number | null;
  answers: number;
  leastAnswers: number;
  surveyAnswers: number;
  levels: { happy: number; neutral: number; unhappy: number };
  quality: Record<'confirmed' | 'notReopened' | 'inTime' | 'audit', number | null>;
  touches: { touch: string; answers: number; net: number | null }[];
  trend: { month: string; label: string; score: number | null }[];
  wards: GrvIndexRow[];
  departments: GrvIndexRow[];
  services: GrvIndexRow[];
  drivers: GrvDriver[];
}

export interface GrvDriver {
  touch: string;
  key: string;
  name: string;
  unhappy: number;
  late: number;
  reopened: number;
}

/** One answer behind the index. */
export interface GrvAnswer {
  touch: string;
  reference: string | null;
  about: string;
  level: GrvHappiness;
  comment: string | null;
  wardNumber: number | null;
  wardName: string | null;
  channel: string;
  officerName: string | null;
  at: string;
}

/** Good governance (SRS GRV-FR-029). */
export interface GrvIndicator {
  key: string;
  label: string;
  value: number | null;
  unit: '%' | 'days' | '';
  of: string | null;
  better: 'up' | 'down';
  state: 'OK' | 'NONE' | 'NOT_CONNECTED';
  change?: number | null;
}

export interface GrvPillar {
  key: string;
  label: string;
  indicators: GrvIndicator[];
}

export interface GrvGovernance {
  month: string;
  label: string;
  running: boolean;
  lastMonth: string;
  asOf: string;
  pillars: GrvPillar[];
}

export interface GrvLeagueRow {
  key: string;
  name: string;
  note: string | null;
  place: number | null;
  score: number | null;
  received: number;
  fixed: number;
  late: number;
  inTime: number | null;
  confirmed: number | null;
  notReopened: number | null;
  audit: number | null;
  days: number | null;
  net: number | null;
}

export interface GrvCommitteeReport {
  month: string;
  label: string;
  score: number | null;
  madeAt: string;
  remarks: string | null;
  placedOn: string | null;
  resolutionNo: string | null;
  placedByName: string | null;
  /** On the one opened. */
  mayPlace?: boolean;
  figures?: {
    pillars: GrvPillar[];
    departments: GrvLeagueRow[];
    bestWards: GrvLeagueRow[];
    worstWards: GrvLeagueRow[];
    happiness: Pick<GrvHappinessIndex, 'score' | 'parts' | 'weights' | 'net' | 'answers' | 'drivers'>;
    hotspots: { found: number; ordered: number; done: number };
  };
}
