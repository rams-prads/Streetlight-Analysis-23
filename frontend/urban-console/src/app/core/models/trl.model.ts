import { PjPage } from '../../shared/ui/register';

/** Module 5 (TRL) Trade Licences: the shapes the API sends (backend app/api/v1/trl). */

export interface TrlAccess {
  permissions: string[];
  username: string;
  tenantId: string;
  today: string;
  licenceYear: number;
  /** "2026-27" */
  yearLabel: string;
  yearEnds: string;
  /** SAMPLE (demo rates), NOTIFIED (the council's) or NONE */
  feeSource: string;
}

export interface TrlWard {
  id: string;
  number: number;
  name: string;
}

export type TrlBasis = 'AREA_ROAD' | 'AREA_SCALE' | 'PER_UNIT';
export type TrlRisk = 'LOW' | 'MEDIUM' | 'HIGH';

export interface TrlClass {
  id: string;
  code: string;
  name: string;
  basis: TrlBasis;
  basisText: string;
  unit: string | null;
  examples: string | null;
  displayOrder: number;
  isActive: boolean;
  /** trades in use in this class */
  trades: number;
}

export interface TrlCategory {
  id: string;
  code: string;
  name: string;
  classCode: string;
  className: string | null;
  basis: TrlBasis | null;
  unit: string | null;
  risk: TrlRisk;
  isGeneral: boolean;
  decideDays: number;
  isActive: boolean;
  /** licences in force */
  licences: number;
}

/** How a fee was worked out: quantity x rate = works out to, raised to the smallest fee, less any concession. */
export interface TrlWorking {
  /** TEMPORARY: days x the day rate, for a stall */
  basis: TrlBasis | 'TEMPORARY';
  classCode: string;
  quantity: number;
  step: number;
  stepLabel: string;
  rate: number;
  worksOut: number;
  minimumFee: number;
  raisedToMinimum: boolean;
  fee: number;
  concessionPercent: number;
  concession: number;
  total: number;
}

export interface TrlRules {
  roadBands: { upTo: number | null }[];
  scales: { name: string; upTo: number | null }[];
  rates: { [classCode: string]: number[] };
  minimumFee: number;
  temporaryPerDay: number;
  msmePercent: number;
  msmeYears: number;
  lateSteps: { from: string; percent: number }[];
}

export interface TrlSchedule {
  id: string;
  effectiveFrom: string;
  endsOn: string | null;
  reference: string;
  source: 'SAMPLE' | 'NOTIFIED';
  note: string | null;
  state: 'IN_FORCE' | 'UPCOMING' | 'ENDED';
  createdBy: string;
  createdAt: string;
  rules: TrlRules;
  bandLabels?: string[];
  scaleLabels?: string[];
  classes?: TrlClass[];
  next?: { id: string; effectiveFrom: string; reference: string } | null;
}

export interface TrlWorkOut {
  working: TrlWorking;
  trade: TrlCategory;
  schedule: { id: string; reference: string; effectiveFrom: string; source: string };
  yearLabel: string;
  msmeYears: number;
  on: string;
}

export type TrlStatus = 'IN_FORCE' | 'NOT_RENEWED' | 'CLOSED' | 'SUSPENDED' | 'CANCELLED';
export type TrlOutcome = 'NEW' | 'ON_TIME' | 'LATE' | 'NOT_RENEWED';

export interface TrlYear {
  year: number;
  label: string;
  outcome: TrlOutcome;
  fee: number;
  latePercent: number;
  lateFee: number;
  paid: number;
  paidOn: string | null;
  receiptNo: string | null;
  payMode: string | null;
  working: TrlWorking | null;
}

export interface TrlTradeRow {
  id: string;
  licenceNo: string;
  name: string;
  owner: string;
  categoryId: string;
  categoryName: string;
  classCode: string;
  className: string | null;
  wardId: string;
  wardNumber: number | null;
  wardName: string | null;
  roadName: string;
  status: TrlStatus;
  validTo: string | null;
  firstYear: number;
  risk: TrlRisk;
  thisYear: TrlYear | null;
  /** fee and today's late fee, for a trade that has not renewed */
  owes: number | null;
}

export interface TrlRegisterSummary {
  total: number;
  inForce: number;
  notRenewed: number;
  closed: number;
  newThisYear: number;
  renewedOnTime: number;
  renewedLate: number;
  paidThisYear: number;
  yearLabel: string;
}

export interface TrlRecord {
  id: string;
  licenceNo: string;
  name: string;
  owner: string;
  ownerMobile: string | null;
  category: { id: string; code: string; name: string; risk: TrlRisk; isGeneral: boolean; decideDays: number };
  tradeClass: { code: string; name: string; basis: TrlBasis; unit: string | null } | null;
  ward: TrlWard | null;
  doorNo: string | null;
  roadName: string;
  roadWidthFt: number;
  areaSqft: number;
  units: number;
  isMsme: boolean;
  status: TrlStatus;
  firstYear: number;
  firstYearLabel: string;
  validTo: string | null;
  closedOn: string | null;
  yearLabel: string;
  fee: { working: TrlWorking | null; charged: boolean; scheduleRef?: string | null; scheduleSource?: string | null; problem?: string } | null;
  owes: { fee: number; latePercent: number; lateFee: number; total: number } | null;
  years: TrlYear[];
  property: { upin: string; address: string; status: string; owners: string[]; totalDue: number } | null;
  propertyUpin: string | null;
  water: { consumerNo: string; category: string; status: string }[];
  /** Fire NOC, food safety and other registrations, with when each ends */
  registrations: TrlRegistrationHeld[];
  /** what kind of business holds the licence, and its PAN, when given */
  business: TrlBusiness | null;
  /** the application the licence was issued from, when it came through PUROJAS */
  application: { applicationNo: string; kind: TrlKind; channel: string; receivedOn: string; decidedBy: string | null; conditions: string[] } | null;
  /** notices, hearings and changes, newest first */
  events: TrlEvent[];
  openCase: TrlEvent | null;
  nextInspection: { id: string; dueOn: string; inspector: string; risk: string } | null;
  enterprise: TrlEnterprise | null;
  auto: TrlAuto;
  /** the last day to pay for a year that renewed by itself */
  payBy: string | null;
  paidAhead: TrlPaidAhead[];
}

/** Where in its building a trade is: a floor or the roof, and what the part holds. */
export interface TrlSpot {
  /** WHOLE for an ordinary shop */
  kind: string;
  kindName: string | null;
  onRoof: boolean;
  floorNo: number | null;
  /** "Floor 2", "On the roof", or empty */
  where: string;
}

export interface TrlSpotKind {
  code: string;
  name: string;
  /** always on the roof, such as a tower */
  roof?: boolean;
}

export interface TrlSpotGiven {
  kind: string;
  floorNo: number | null;
  onRoof: boolean;
}

/** An industry, small service business, startup, IT office or home business, and what its number gives it. */
export interface TrlEnterprise {
  id: string;
  kind: string;
  kindName: string;
  scale: string | null;
  scaleName: string | null;
  number: string | null;
  register: string | null;
  checkState: 'NONE' | 'PENDING' | 'FOUND' | 'NOT_FOUND';
  checkText: string;
  checkedOn: string | null;
  note: string | null;
  selfCertified: boolean;
  noVisitsUntil: string | null;
}

export interface TrlEnterpriseRow extends TrlEnterprise {
  name: string;
  applicationNo: string | null;
  licenceNo: string | null;
}

export interface TrlEnterpriseRules {
  kinds: { code: string; name: string; asks: ('scale' | 'udyam' | 'startup')[] }[];
  scales: { code: string; name: string }[];
  startupPattern: string;
  startupHint: string;
}

export interface TrlLets {
  ownWord: boolean;
  noVisitYears: number;
  concession: boolean;
}

/** An application of the state's single window. */
export interface TrlWindowRow {
  windowRef: string;
  applicationNo: string;
  name: string;
  applicant: string;
  receivedOn: string;
  decideBy: string;
  status: TrlAppStatus;
  statusText: string;
  licenceNo: string | null;
  late: boolean;
  toSend: boolean;
}

export interface TrlAuto {
  offered: boolean;
  on: boolean;
  since: string | null;
}

export interface TrlPaidAhead {
  yearLabel: string;
  fee: number;
  receiptNo: string;
}

/** What the other modules were told of a licence, and what each did. */
export interface TrlPublication {
  id: string;
  licenceNo: string;
  name: string | null;
  why: string;
  whyText: string;
  at: string;
  /** something in it needs a person */
  waiting: boolean;
  results: { module: string; moduleName: string; state: 'DONE' | 'NONE' | 'WAIT'; text: string }[];
}

export interface TrlPlaceInfo {
  spot: TrlSpot | null;
  kinds: TrlSpotKind[];
  floors: number[];
  last: TrlPublication | null;
  canChange: boolean;
}

/** How renewals, GST and a certificate of vending are set. */
export interface TrlOptions {
  autoRenewal: boolean;
  maxYears: number;
  forRisks: TrlRisk[];
  remindDays: number[];
  autoPayDays: number;
  gst: { code: string; name: string; percent: number }[];
  vendingFee: number;
  startsOn: string | null;
  lastChange: { on: string; reason: string } | null;
  canChange: boolean;
}

export interface TrlEvent {
  type: 'NOTICE' | 'CASE' | 'CHANGE' | 'INSPECTION';
  on: string;
  tone: 'pending' | 'neutral' | 'info';
  open: boolean;
  ref: string;
  text: string;
  kind?: 'SHOW_CAUSE' | 'REVISION';
  suspendUntil?: string | null;
  decision?: string | null;
}

export interface TrlRegistrationHeld {
  kind: string;
  name: string;
  number: string;
  validTo: string | null;
  remindOn: string | null;
  state: 'IN_FORCE' | 'ENDING' | 'ENDED';
}

// ---- phase 2: apply, decide, issue ----------------------------------------------------------------------------------

export type TrlKind = 'NEW' | 'PART_AREA' | 'TEMPORARY' | 'CHANGE' | 'SHIFT' | 'SURRENDER';
export type TrlAppStatus = 'PAYMENT_DUE' | 'WITH_DESK' | 'RETURNED' | 'REJECTED' | 'ISSUED';
export type TrlCheckState = 'ok' | 'wait' | 'bad' | 'na' | 'info';

/** The service-time clock of an application with the desk. */
export interface TrlClock {
  dueOn: string;
  limitDays: number;
  /** negative when late */
  daysLeft: number;
  /** share of the service time used, 0.04 to 1 */
  used: number;
  state: 'ok' | 'soon' | 'late';
}

export interface TrlApplicationRow {
  id: string;
  applicationNo: string;
  kind: TrlKind;
  kindText: string;
  title: string;
  line: string;
  applicant: string;
  status: TrlAppStatus;
  statusText: string;
  receivedOn: string;
  decidedOn: string | null;
  fee: number;
  /** the fee with its GST, once there is a fee to pay */
  toPay: number | null;
  licenceNo: string | null;
  isGeneral: boolean;
  wardNumber: number | null;
  wardName: string | null;
  clock: TrlClock | null;
}

export interface TrlCheck {
  state: TrlCheckState;
  what: string;
  text: string;
  items: string[];
}

export interface TrlNote {
  id: string;
  kind: 'APPLICANT' | 'STAFF' | 'INSPECTION' | 'DECISION' | 'SYSTEM';
  by: string;
  at: string;
  text: string;
}

export interface TrlApplication extends TrlApplicationRow {
  who: string;
  mobile: string | null;
  where: string;
  activity: string | null;
  placeNote: string | null;
  category: { id: string; code: string; name: string; risk: TrlRisk; isGeneral: boolean; decideDays: number } | null;
  tradeClass: { code: string; name: string; basis: TrlBasis; unit: string | null } | null;
  areaSqft: number;
  roadWidthFt: number;
  units: number;
  tenure: 'OWN' | 'RENT' | null;
  propertyUpin: string | null;
  isMsme: boolean;
  udyamNo: string | null;
  tempFrom: string | null;
  tempTo: string | null;
  working: TrlWorking | null;
  schedule: { reference: string; source: string } | null;
  registrations: { kind: string; name: string; number: string; validTo: string | null }[];
  business: TrlBusiness | null;
  documents: { name: string; ref: string; code?: string }[];
  declarations: string[];
  conditions: string[];
  notes: TrlNote[];
  decidedBy: string | null;
  paidOn: string | null;
  receiptNo: string | null;
  channel: string;
  /** what other records say; empty for the trader */
  checks: TrlCheck[];
  /** for a change, a move or a closing: the licence as it is and as asked */
  change: TrlChange | null;
  /** the one-time penalty in the fee, for a place found trading without a licence */
  penalty: { percent: number; amount: number; fee: number; caseRef: string; noticeOn: string | null } | null;
  gst: number;
  gstPercent: number;
  spot: TrlSpot | null;
  enterprise: TrlEnterprise | null;
  /** when it came through the state's single window */
  window: { ref: string; decideBy: string; receivedOn: string } | null;
}

export interface TrlChangeSide {
  tradeName: string;
  categoryId: string;
  trade: string;
  areaSqft: number;
  units: number;
  roadWidthFt: number;
  ownerName: string;
  propertyUpin: string | null;
  place: string | null;
  closeFrom?: string;
}

export interface TrlChange {
  before: TrlChangeSide;
  after: TrlChangeSide;
  paidThisYear: number;
  extra: number;
  closeFrom: string | null;
}

export interface TrlDeskSummary {
  withDesk: number;
  late: number;
  dueSoon: number;
  paymentDue: number;
  returned: number;
  rejected: number;
  issued: number;
  issuedThisYear: number;
  issuedAtOnce: number;
  total: number;
}

export interface TrlCertificate {
  city: string;
  tenantId: string;
  signerTitle: string;
  display: string;
  kind: 'YEAR' | 'PART_AREA' | 'TEMPORARY';
  licenceNo: string;
  title: string;
  tradeName: string;
  licensee: string;
  trade: string;
  place: string;
  licensedFor: string;
  partOfBuilding: boolean;
  feePaid: number;
  lateFee: number;
  receiptNo: string | null;
  issuedOn: string | null;
  how: string;
  validFrom: string | null;
  validTo: string | null;
  conditions: string[];
  /** the fee came from the sample rates: the licence prints SAMPLE */
  sample: boolean;
}

export interface TrlPublicCheck {
  found: boolean;
  city?: string;
  licenceNo?: string;
  tradeName?: string;
  trade?: string;
  place?: string;
  state?: 'IN_FORCE' | 'NOT_RENEWED' | 'CLOSED' | 'SUSPENDED' | 'CANCELLED' | 'ENDED' | 'NOT_STARTED';
  validFrom?: string | null;
  validTo?: string | null;
  closedOn?: string | null;
  temporary?: boolean;
  /** a street vendor's certificate of vending, not a trade licence */
  vending?: boolean;
}

// ---- the trader's portal --------------------------------------------------------------------------------------------

export interface TrlRegistrationKind {
  code: string;
  name: string;
  issuedBy: string;
  example: string;
  /** the form of its number, when the city checks one (a regular expression) */
  pattern?: string;
  patternHint?: string;
  hasEnd?: boolean;
}

/** A registration from another authority that an application must have, with the reason, from the city's rules. */
export interface TrlRequirement {
  kind: string;
  name: string;
  why: string[];
  sources: string[];
  example?: string | null;
  pattern?: string | null;
  patternHint?: string | null;
  /** false for a receipt, which has no end date to give */
  hasEnd?: boolean;
}

/** A paper to attach to an application, with the reason it is asked for. */
export interface TrlPaperNeed {
  code: string;
  name: string;
  why: string[];
  sources: string[];
}

/** What kind of business holds a licence, and its PAN. */
export interface TrlBusiness {
  constitution: string;
  name: string;
  pan: string | null;
}

export interface TrlPortalSetup {
  name: string;
  today: string;
  yearLabel: string;
  yearEnds: string;
  feeSource: string;
  roadBands: string[];
  minimumFee: number;
  temporaryPerDay: number;
  msmePercent: number;
  msmeYears: number;
  registrationKinds: TrlRegistrationKind[];
  declarations: string[];
  temporary: { decideDays: number; maxDays: number };
  partArea: { decideDays: number };
  /** the kinds of business a licence can be held by */
  constitutions: { code: string; name: string }[];
  /** what may be licensed in part of a building */
  spotKinds: TrlSpotKind[];
  enterprise: TrlEnterpriseRules;
  wards: TrlWard[];
}

export interface TrlPlace {
  id: string;
  upin: string;
  oldAssessmentNo: string | null;
  doorNo: string | null;
  address: string;
  ward: TrlWard | null;
  builtSqft: number;
  usage: string[];
  residentialOnly: boolean;
  owners: string[];
  totalDue: number | null;
  yours: boolean;
  mobile: string | null;
  roadName: string;
  /** the floors on the property tax record */
  floorNos?: number[];
  /** what the city's layers say about this plot (GIS phase G3) */
  site?: TrlSite | null;
}

export interface TrlPortalTrade {
  id: string;
  code: string;
  name: string;
  classCode: string;
  className: string;
  basis: TrlBasis;
  unit: string | null;
  isGeneral: boolean;
  decideDays: number;
  risk: TrlRisk;
  needs: { kind: string; name: string; aboveArea: number | null; aboveUnits: number | null }[];
}

export interface TrlQuote {
  working: TrlWorking;
  fee: number;
  gst: number;
  gstPercent: number;
  /** the fee with its GST */
  toPay: number;
  /** what the enterprise given is let off */
  lets: TrlLets;
  instant: boolean;
  decideDays: number;
  /** registrations this application must have, each with why */
  needs: TrlRequirement[];
  /** papers to attach, each with why */
  documents: TrlPaperNeed[];
  /** reasons the application cannot be sent at all */
  blocks: string[];
  /** reasons the licensing section must decide it, so it is not issued at once */
  deskReasons: string[];
  yearLabel: string;
  validTo: string;
  schedule: { reference: string; source: string };
}

export interface TrlMyLicence {
  id: string;
  licenceNo: string;
  name: string;
  trade: string;
  status: TrlStatus;
  validTo: string | null;
  place: string;
  fee: number | null;
  paid: number;
  /** late fee paid this year, which a petition may ask back */
  lateFee: number;
  yearLabel: string;
  year: number;
  renewal: { canRenew: boolean; total: number | null; latePercent: number | null; yearLabel: string | null; reason: string | null;
    /** how many years can be paid for together */
    years?: number };
  petition: { caseNo: string; status: string; decision: string | null } | null;
  openChange: string | null;
  /** the licence as it stands, which a change starts from */
  categoryId: string;
  areaSqft: number;
  units: number;
  roadWidthFt: number;
  ownerName: string;
  /** the business's GST number, when it has given one */
  gstin: string | null;
  propertyUpin: string | null;
  spot: TrlSpot | null;
  auto: TrlAuto;
  payBy: string | null;
  paidAhead: TrlPaidAhead[];
}

export interface TrlPaid {
  receiptNo: string;
  licenceNo: string;
  amount: number;
  paidOn: string;
  mode: string;
  validTo: string;
  certificate: TrlCertificate | null;
  /** when an application was paid for */
  application?: TrlApplication;
}

// ---- phase 3: renewals, changes and hearings ------------------------------------------------------------------------

export interface TrlSeason {
  year: number;
  yearLabel: string;
  today: string;
  ended: number;
  renewed: number;
  onTime: number;
  late: { percent: number; count: number }[];
  notRenewed: number;
  owed: number;
  latePercentNow: number;
  newThisYear: number;
  newAtOnce: number;
  seasonOpened: string;
  yearStarts: string;
  yearEnds: string;
  lateSteps: { from: string; percent: number }[];
  next: { yearLabel: string; opensOn: string; ending: number; lowRiskOnTime: number; noMobile: number; autoRenewal: boolean };
  noticesSentOn: string | null;
  noticesSent: number;
  noticeReplyDays: number;
}

export interface TrlCurve {
  from: string;
  to: string;
  points: { date: string; count: number; that: number }[];
}

export interface TrlRenewalRow {
  id: string;
  licenceNo: string;
  name: string;
  owner: string;
  wardNumber: number | null;
  wardName: string | null;
  fee: number;
  latePercent: number;
  lateFee: number;
  owes: number;
  hasMobile: boolean;
  validTo: string | null;
  notice: { no: string; on: string; channel: string; channelText: string } | null;
}

export interface TrlNoticePreview {
  count: number;
  sms: number;
  post: number;
  owed: number;
  latePercent: number;
  replyDays: number;
  example: string | null;
}

export interface TrlRenewalQuote {
  canRenew: boolean;
  reason?: string;
  opensOn?: string;
  year?: number;
  yearLabel?: string;
  fee?: number;
  latePercent?: number;
  lateFee?: number;
  gst?: number;
  gstPercent?: number;
  total?: number;
  /** one or more years in one payment, each with its total */
  choices?: { years: number; total: number; validTo: string }[];
  ahead?: { yearLabel: string; fee: number; gst: number }[];
  /** for a year that renewed by itself: the last day to pay without a late fee */
  payBy?: string | null;
  working?: TrlWorking;
  validTo?: string;
  schedule?: { reference: string; source: string };
  /** the late-fee steps, from "MM-DD" of the licence year */
  lateSteps?: { from: string; percent: number }[];
}

export interface TrlCounterToday extends PjPage<{ receiptNo: string; payer: string; licenceNo: string | null; amount: number; mode: string; at: string }> {
  cash: number;
  nonCash: number;
  count: number;
  closed: TrlDayClose | null;
  today: string;
}

export interface TrlDayClose {
  id: string;
  collector: string;
  /** the name of the person who took the money */
  collectorName: string;
  closeDate: string;
  receiptCount: number;
  systemCash: number;
  systemNonCash: number;
  declaredCash: number;
  receivedCash: number | null;
  variance: number | null;
  status: 'SUBMITTED' | 'VERIFIED';
  verifiedBy: string | null;
  remark: string | null;
  banked: boolean;
}

export type TrlCaseKind = 'SHOW_CAUSE' | 'REVISION';

export interface TrlCaseRow {
  id: string;
  caseNo: string;
  kind: TrlCaseKind;
  kindText: string;
  status: 'OPEN' | 'RECOMMENDED' | 'DECIDED';
  licenceNo: string;
  tradeName: string;
  owner: string;
  licenceStatus: TrlStatus;
  wardNumber: number | null;
  wardName: string | null;
  filedOn: string;
  hearingOn: string | null;
  replyBy: string | null;
  proposal: 'SUSPEND' | 'CANCEL' | null;
  year: number | null;
  yearLabel: string | null;
  amount: number | null;
  recommendation: 'KEEP' | 'REDUCE' | 'WAIVE' | null;
  recommendedPercent: number | null;
  decision: string | null;
  decisionText: string | null;
  decidedOn: string | null;
  refund: number | null;
  suspendUntil: string | null;
}

export interface TrlCase extends TrlCaseRow {
  reason: string;
  found: string | null;
  trade: string;
  filedBy: string;
  recommendedBy: string | null;
  decidedBy: string | null;
  notes: { by: string; at: string; text: string }[];
  notice: { no: string; issuedOn: string; channel: string; channelText: string; text: string } | null;
  licenceYear: { fee: number; latePercent: number; lateFee: number; paidOn: string | null; receiptNo: string | null } | null;
  appeal: string | null;
}

export interface TrlChangeQuote {
  working: TrlWorking | null;
  newFee?: number;
  paidThisYear: number;
  extra: number;
  basis?: TrlBasis;
  unit?: string | null;
  decideDays: number;
  yearLabel?: string;
}

// ---- phase 4: inspections, unlicensed trades and the monthly drive -------------------------------------------------------

export type TrlSource = 'PROPERTY_TAX' | 'POWER' | 'PHOTO' | 'COMPLAINT' | 'ONLINE';

export interface TrlInspectionsSetup {
  inspectors: { username: string; name: string }[];
  everyMonths: Partial<Record<TrlRisk, number>>;
  atPlaceMetres: number;
  trades: { id: string; name: string; risk: TrlRisk }[];
  me: string;
  today: string;
}

export interface TrlInspectionsSummary {
  week: number;
  high: number;
  overdue: number;
  drive: number;
  doneThisMonth: number;
  findingsThisMonth: number;
  weekEnds: string;
  today: string;
  everyMonths: Partial<Record<TrlRisk, number>>;
  byInspector: { username: string; name: string; due: number }[];
  /** the inspector's own visits this week, for an inspector */
  mine: number | null;
}

export interface TrlInspectionRow {
  id: string;
  kind: 'ROUTINE' | 'DRIVE_SAMPLE' | 'DRIVE_PLACE' | 'DRIVE_LAPSED';
  /** where a reported visit was sent from, and how far from the shop (GIS phase G5) */
  proofStatus?: TrlProofStatus | null;
  awayM?: number | null;
  kindText: string;
  dueOn: string;
  status: 'DUE' | 'DONE' | 'CANCELLED';
  result: 'CLEAR' | 'FINDINGS' | 'TRADING' | 'NOT_A_TRADE' | 'NOT_FOUND' | null;
  resultText: string;
  findings: number;
  risk: TrlRisk;
  inspector: string;
  inspectorName: string;
  doneOn: string | null;
  ward: { id: string; number: number; name: string } | null;
  name: string;
  trade: string;
  place: string;
  licenceNo?: string;
  suspectRef?: string | null;
}

export interface TrlInspection extends TrlInspectionRow {
  proof?: TrlVisitProof | null;
  /** a trade charged by its road: the width on record, which the visit may correct */
  asksRoadWidth?: boolean;
  roadWidthFt?: number;
  shop?: { lat: number; lng: number; approximate: boolean; directions: string } | null;
  owner?: string;
  licenceStatus?: string;
  areaSqft?: number;
  units?: number;
  lastVisit?: { on: string; result: string; resultText: string; findings: number; by: string } | null;
  suspect?: { ref: string; score: number; sources: string[]; status: string; categoryId: string | null; signText: string | null } | null;
  propertyUpin: string | null;
  hasPoint: boolean;
  atPlaceMetres: number;
  every: string;
  questions: string[];
  answers: { question: string; ok: boolean }[];
  note: string | null;
  photos: { name: string; ref: string; takenAt?: string | null; lat?: number | null; lng?: number | null }[];
  distanceM: number | null;
  doneAt: string | null;
  drive: string | null;
}

export interface TrlUnlicensedSummary {
  open: number;
  strong: number;
  strongAt: number;
  foundLast30: number;
  notices: number;
  inDrive: number;
  licensedThisYear: number;
  closedThisYear: number;
  sources: { code: TrlSource; name: string; says: string; open: number; sample: boolean; live: boolean }[];
  matchedAt: string | null;
  today: string;
  penaltySteps: { withinDays?: number; percent: number }[];
  replyDays: number;
}

export interface TrlSuspectRow {
  ref: string;
  door: string | null;
  road: string | null;
  propertyUpin: string | null;
  ward: { id: string; number: number; name: string } | null;
  looksLike: string | null;
  signText: string | null;
  sources: TrlSource[];
  score: number;
  strength: 'STRONG' | 'LIKELY' | 'WEAK';
  status: 'NEW' | 'IN_DRIVE' | 'NOTICE' | 'LICENSED' | 'CLOSED';
  statusText: string;
  foundOn: string;
  inDrive: boolean;
  replyBy: string | null;
  closedOn: string | null;
}

export interface TrlSuspect extends TrlSuspectRow {
  records: { code: TrlSource; name: string; says: string; items: { ref: string; text: string; seenOn: string; sample: boolean }[] }[];
  penalty: { steps: { withinDays?: number; percent: number }[]; replyDays: number; nowPercent: number | null };
  estimate: { fee: number; areaSqft: number; roadWidthFt: number; trade: string } | null;
  outcome: string | null;
  noticeOn: string | null;
  licence?: { licenceNo: string; name: string };
  visits: { id: string; dueOn: string; doneOn: string | null; status: string; result: string | null; note: string | null; inspector: string }[];
}

export interface TrlDrive {
  month: string;
  monthLabel: string;
  status: 'PLANNING' | 'SENT';
  driveNo: string | null;
  dueOn: string;
  sampleSize: number;
  sentOn: string | null;
  places: number;
  /** licences not renewed picked from the City Map */
  lapsed: number;
  stillTrading?: number;
  byInspector: { name: string; visits: number; done?: number }[];
  visits?: number;
  done?: number;
  trading?: number;
  closed?: number;
  findings?: number;
  message?: string;
}

// ---- phase 5: street vending --------------------------------------------------------------------------------------------

export type TrlZoneKind = 'FREE' | 'RESTRICTED' | 'NONE';

export interface TrlVendingSummary {
  certified: number;
  waiting: number;
  notEligible: number;
  counted: number;
  spots: number;
  zones: number;
  population: number;
  populationNote: string | null;
  capPercent: number;
  cap: number;
  surveyYear: number | null;
  nextSurvey: number | null;
  byKind: { kind: string; text: string; count: number }[];
  groups: { label: string; count: number }[];
  committee: { members: number; chair: string | null; vendorMembers: number; vendorWomen: number; nextMeeting: string | null;
    lastAudit: string | null; nextAudit: string | null };
  gasDue: number;
  finesDue: number;
  goodsHeld: number;
  actions30: number;
  relocations: number;
  disputes: { committee: number; court: number };
  kept: { group: string; label: string; percent: number }[];
  today: string;
}

export interface TrlZone {
  id: string;
  code: string;
  name: string;
  kind: TrlZoneKind;
  kindText: string;
  spots: number;
  held: number;
  free: number;
  waiting: number;
  hours: string;
  ward: { id: string; number: number; name: string } | null;
}

export interface TrlDraw {
  drawnOn: string;
  spots: number;
  entrants: number;
  seed: number;
  drawnBy: string;
  winners: { surveyNo: string; name: string; spot: string; kept: string | null; covNo: string | null }[];
}

export interface TrlZoneDetail extends TrlZone {
  decisions: { refNo: string; on: string; text: string }[];
  keptPlan: { group: string; label: string; count: number }[];
  drawNeeded: boolean;
  lastDraw: TrlDraw | null;
}

export interface TrlVendorRow {
  id: string;
  surveyNo: string;
  covNo: string | null;
  name: string;
  goods: string;
  kind: string;
  kindText: string;
  status: 'CERTIFIED' | 'WAITING' | 'NOT_ELIGIBLE' | 'CANCELLED';
  statusText: string;
  zone: { code: string; name: string; kind?: TrlZoneKind; hours?: string } | null;
  spotNo: string | null;
  waitingRank: number | null;
  validTo: string | null;
}

export interface TrlVendor extends TrlVendorRow {
  mobile: string | null;
  isWoman: boolean;
  social: string;
  hasDisability: boolean;
  surveyYear: number;
  issuedOn: string | null;
  notEligibleReason: string | null;
  city: string;
  signerTitle: string | null;
  actions: { refNo: string; on: string; kind: string; kindText: string; reason: string; amount: number | null; status: string }[];
  disputes: { about: string; filedOn: string; status: string; caseRef: string | null }[];
  /** what was recorded when the vendor was counted in the street */
  survey: { hasPhoto: boolean; place: string | null; timing: string | null; sinceYear: number | null; countedOn: string } | null;
  /** who may carry on after the vendor */
  nominee: { name: string; relation: string; relationText: string; hasMobile: boolean } | null;
  renewal: { canRenew: boolean; reason?: string; fee?: number; gst?: number; gstPercent?: number; total?: number; validTo?: string };
  renewals: { on: string; from: string | null; to: string; fee: number; receiptNo: string | null; toNominee: boolean; oldName: string | null; note: string | null }[];
}

export interface TrlTvcMember {
  id: string;
  name: string;
  role: 'CHAIR' | 'OFFICIAL' | 'VENDOR' | 'CIVIL';
  isWoman: boolean;
  termTo: string | null;
}

export interface TrlTvcMakeup {
  members: number;
  vendorShare: number;
  vendorWomen: number;
  quorum: number;
  problems: string[];
  canManage: boolean;
}

export interface TrlTvcMeeting {
  meetingNo: string;
  on: string;
  place: string;
  agenda: string[];
  status: 'PLANNED' | 'HELD';
  present: string[];
  membersThen: number | null;
  minutes: string | null;
  decisions: { refNo: string; text: string; reason: string | null }[];
}

export interface TrlTvcDecision {
  refNo: string;
  on: string;
  kind: string;
  text: string;
  reason: string | null;
  meetingNo: string | null;
}

export interface TrlVendCharter {
  version: number;
  publishedOn: string;
  items: { promise: string; days: number | null }[];
}

export interface TrlSocialAudit {
  auditNo: string;
  on: string;
  auditor: string;
  vendorsHeard: number;
  findings: { text: string; action: string | null; doneOn: string | null }[];
  open: number;
}

export interface TrlMobileUnit {
  licenceNo: string;
  name: string;
  kind: string;
  kindText: string;
  operator: string;
  place: string;
  hours: string;
  stalls: number;
  validTo: string;
  gasCheckedOn: string | null;
  gasDue: string;
  gasState: 'OK' | 'DUE' | 'OVERDUE' | 'FAILED';
  gasNote: string | null;
}

export interface TrlVendAction {
  refNo: string;
  on: string;
  kind: 'WARNING' | 'FINE' | 'SEIZURE';
  kindText: string;
  vendorName: string;
  vendorNo: string | null;
  vendorStatus: string;
  place: string;
  reason: string;
  amount: number | null;
  items: string[];
  perishable: boolean;
  returnBy: string | null;
  status: 'DUE' | 'PAID' | 'WAIVED' | 'HELD' | 'RETURNED' | 'DONE';
  closedOn: string | null;
  receiptNo: string | null;
  note: string | null;
}

export interface TrlRelocation {
  id: string;
  from: string;
  to: string;
  noticeOn: string;
  moveBy: string;
  decision: string | null;
  vendors: { vendorId: string; name: string; covNo: string | null; movedOn: string | null }[];
}

export interface TrlVendDispute {
  vendorName: string;
  about: string;
  filedOn: string;
  status: string;
  statusText: string;
  caseRef: string | null;
  outcome: string | null;
}

// ---- phase 6: oversight (TRL-T20) ----------------------------------------------------------------------------------------

/** Trades counted for one ward, trade or road band: the licensed share sets those in force against every trade known. */
export interface TrlShareRow {
  inForce: number;
  notRenewed: number;
  suspended: number;
  closed: number;
  newThisYear: number;
  /** Places still open that enough other records say are trading without a licence. */
  likely: number;
  known: number;
  /** Whole percent; null when no trade is known there. */
  share: number | null;
  /** Below the share the city counts as good. */
  low: boolean;
  /** Licence fees with late fees paid this licence year. */
  fees: number;
  /** What the trades not renewed owe today, with the late fee now due. */
  owed: number;
}

export interface TrlWardReport extends TrlShareRow {
  wardId: string;
  number: number;
  name: string;
}

export interface TrlWardDetail extends TrlWardReport {
  inspector: string | null;
  inspectionsDue: number;
  inspectionsOverdue: number;
  goodShare: number;
  note: string;
}

export interface TrlCityReport {
  yearLabel: string;
  today: string;
  goodShare: number;
  likelyAt: number;
  total: TrlShareRow;
  lowest: TrlWardReport | null;
  belowGood: number;
  wardCount: number;
  /** The lowest wards, as many as the city's setting shows on the Commissioner's home. */
  wards: TrlWardReport[];
  applicationsLate: number;
  latePercentNow: number;
  note: string;
}

export interface TrlTradeReport extends TrlShareRow {
  key: string;
  code: string;
  name: string;
  examples?: string | null;
  className?: string;
  risk?: TrlRisk;
}

export interface TrlRoadReport extends TrlShareRow {
  key: string;
  name: string;
  /** Fees this year for each licence in force. */
  averageFee: number;
}

/** Where a record stands on the map (GIS phase G1), and how that was decided: GET /trl/map/place. */
export interface TrlMapPlace {
  lat: number;
  lng: number;
  /** INSPECTOR_GPS, OFFICER_PIN, APPLICANT_PIN, PARCEL, SAMPLE or WARD_CENTRE */
  source: string;
  sourceText: string;
  approximate: boolean;
  accuracyM: number | null;
  setBy: string | null;
  setAt: string | null;
}

export interface TrlPlaceAnswer {
  kind: string;
  ref: string;
  place: TrlMapPlace | null;
  upin: string | null;
  ward: { wardId: string; wardNumber: number; wardName: string; bbox: number[] | null } | null;
  canMove: boolean;
  canForget: boolean;
}

export type TrlProofStatus = 'ON_SITE' | 'AWAY' | 'FIRST_FIX' | 'NO_POSITION';

export interface TrlVisitProof {
  status: TrlProofStatus;
  statusText: string;
  distanceM: number | null;
  accuracyM: number | null;
  reason: string | null;
  /** the shop's position on the map was set from this visit */
  placed: boolean;
}

/** What the phone's position means for a visit (POST /trl/inspections/{id}/where). */
export interface TrlWhere {
  status: TrlProofStatus;
  statusText: string;
  distanceM: number | null;
  radiusM: number;
  goodAccuracyM: number;
  accuracyOk: boolean;
  needsReason: boolean;
  canMove: boolean;
  willLearn: boolean;
  shopApproximate: boolean;
}

/** What applies where an officer stands (GET /trl/vending/here, GIS phase G4). */
export interface TrlVendHere {
  zone: {
    id: string; code: string; name: string; kind: 'FREE' | 'RESTRICTED' | 'NONE'; kindText: string; hours: string;
    spots: number; held: number; free: number; inside: boolean; distanceM: number; approximate: boolean;
  } | null;
  vendor: {
    surveyNo: string; covNo: string | null; name: string; status: string; zone: { code: string; name: string } | null;
    spotNo: string | null; inOwnZone: boolean | null; fromZoneM: number | null; fromSpotM: number | null;
  } | null;
  notes: string[];
  /** The fine the place itself points to, when the zone's outline is exact. */
  fineCode: string | null;
}

/** The road in front of a plot and the master plan's land use there (GIS phase G3). */
export interface TrlSite {
  road: { name: string | null; widthFt: number | null; notified: boolean; approximate: boolean; distanceM: number } | null;
  landUse: { code: string; name: string; approximate: boolean } | null;
}

/** A road width measured that differs from what was given or mapped, for Town Planning (GET /trl/reports/road-widths). */
export interface TrlRoadGap {
  ref: string;
  road: string | null;
  wardNumber: number | null;
  wardName: string | null;
  givenFt: number | null;
  mapFt: number | null;
  mapApproximate: boolean;
  measuredFt: number;
  measuredOn: string;
  measuredBy: string;
}
