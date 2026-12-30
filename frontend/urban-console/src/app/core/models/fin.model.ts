/** Module 4 (Finance & Accounting) shapes, as /api/v1/fin returns them. */

export interface FinAccess {
  permissions: string[];
  username: string;
  tenantId: string;
  chartSource: 'NONE' | 'SAMPLE' | 'OFFICIAL';
  hasChart: boolean;
}

export type FinHeadType = 'INCOME' | 'EXPENSE' | 'LIABILITY' | 'ASSET';

export interface FinHead {
  id: string;
  code: string;
  name: string;
  headType: FinHeadType;
  parentCode: string | null;
  isPosting: boolean;
  kind: string;
  isActive: boolean;
}

/** A fund or a function. */
export interface FinCodeName {
  id: string;
  code: string;
  name: string;
  isActive: boolean;
}

export interface FinWard {
  id: string;
  number: number;
  name: string;
}

export interface FinYear {
  id: string;
  code: string;
  startDate: string;
  endDate: string;
  closedMonths: number;
  isCurrent: boolean;
  closeStatus?: string | null;
}

export interface FinPeriod {
  id: string;
  month: string;
  startDate: string;
  endDate: string;
  status: 'OPEN' | 'CLOSED';
  changedBy: string | null;
  changedAt: string | null;
  reason: string | null;
  waitingVouchers: number;
}

export type FinVoucherType = 'JOURNAL' | 'RECEIPT' | 'PAYMENT' | 'CONTRA' | 'OPENING' | 'CLOSING';
export type FinVoucherStatus = 'DRAFT' | 'SUBMITTED' | 'POSTED' | 'REJECTED' | 'DISCARDED';

export interface FinVoucherRow {
  id: string;
  draftNo: string;
  voucherNo: string | null;
  voucherType: FinVoucherType;
  fundId: string;
  fundCode: string;
  fundName: string;
  voucherDate: string;
  narration: string;
  reference: string | null;
  total: number;
  status: FinVoucherStatus;
  isReversal: boolean;
  isReversed: boolean;
  sourceModule: 'MANUAL' | 'PTX' | 'WTR' | 'TRL' | 'UCH' | 'BANK' | 'DEPOSIT';
  preparedBy: string;
  submittedAt: string | null;
  decidedBy: string | null;
  decidedAt: string | null;
  decisionRemark: string | null;
  /** Why this person may not approve it (waiting vouchers only). */
  blocker?: string | null;
}

export interface FinVoucherLine {
  lineNo: number;
  accountHeadId: string;
  accountCode: string;
  accountName: string;
  accountKind: string;
  functionId: string;
  functionName: string;
  wardId: string | null;
  wardLabel: string | null;
  functionaryId?: string | null;
  functionaryName?: string | null;
  officeId?: string | null;
  officeName?: string | null;
  debit: number;
  credit: number;
  narration: string | null;
}

export interface FinVoucher extends FinVoucherRow {
  /** How many module records an automatic voucher was made from. */
  sourceEntries: number;
  lines: FinVoucherLine[];
  reversalOf?: { id: string; number: string };
  reversedBy?: { id: string; number: string };
  pendingReversal: { id: string; number: string } | null;
  history: { action: string; by: string; at: string; detail: any }[];
  approveBlocker: string | null;
  can: { edit: boolean; submit: boolean; discard: boolean; recall: boolean; approve: boolean; reject: boolean; reverse: boolean };
}

export interface FinBalance {
  amount: number;
  side: 'Dr' | 'Cr';
}

export interface FinLedgerRow {
  voucherId: string;
  voucherNo: string;
  voucherDate: string;
  voucherType: FinVoucherType;
  narration: string;
  reference: string | null;
  fundCode: string;
  functionName: string;
  debit: number;
  credit: number;
  balance: FinBalance;
}

export interface FinLedgerSummary {
  head: { id: string; code: string; name: string; headType: FinHeadType; kind: string };
  from: string;
  to: string;
  opening: FinBalance;
  debit: number;
  credit: number;
  closing: FinBalance;
}

export interface FinCashAccount {
  id: string;
  code: string;
  name: string;
  kind: string;
  balance: FinBalance;
}

export interface FinTrialRow {
  headId: string;
  code: string;
  name: string;
  headType: FinHeadType;
  kind: string;
  opening: FinBalance;
  debit: number;
  credit: number;
  closing: FinBalance;
}

export interface FinTrialSummary {
  asOf: string;
  from: string;
  debit: number;
  credit: number;
  closingDebit: number;
  closingCredit: number;
  balanced: boolean;
  /** One office's account with the others, which closes the gap between its two sides; null for the whole city. */
  withOffices?: { officeName: string; debit: number; credit: number; opening: { amount: number; side: 'Dr' | 'Cr' }; closing: { amount: number; side: 'Dr' | 'Cr' } } | null;
  /** Each kind of account: how many accounts, and their net balance (debit minus credit). */
  byType?: { headType: FinHeadType; accounts: number; net: number }[];
}

export interface FinDashboard {
  today: string;
  chartSource: string;
  setup: { hasChart: boolean; yearCode: string | null; openingPosted: boolean };
  work?: { toApprove: number; mySent: number; myDrafts: number; myRejected: number };
  monthsToClose?: string[];
  money?: { held: number; receivedThisMonth: number; paidThisMonth: number };
  incoming?: { toPost?: number; suspense?: number; closesToBank?: number; depositsToConfirm?: number };
  closing?: { statementLinesToMatch?: number; reconciliationsToApprove?: number; yearClosesToApprove?: number; payrollToPass?: number; staffClaimsToApprove?: number; certificatesToApprove?: number; auditToAnswer?: number; auditRepliesToReview?: number; accountsToPublish?: number };
  outgoing?: {
    billsToPass?: number; billsReturned?: number; billsToPay?: number; paymentsToApprove?: number; paymentsAtBank?: number;
    payeesToVerify?: number; advancesToApprove?: number; budgetsToApprove?: number; movesToApprove?: number;
  };
}

/** Money ahead, for the home graph: what was held each day, and what is expected to come in and go out. */
export type FinAheadGroup = 'due' | 'waiting' | 'usual' | 'income' | 'trial';

export interface FinAheadEvent {
  id: string;
  date: string;
  what: string;
  /** A name short enough for a month column. */
  short: string;
  who: string;
  /** Minus is money out. */
  amount: number;
  group: FinAheadGroup;
  /** Its date is fixed: a trial may leave it out but not move it. */
  fixed: boolean;
  /** Money tied to a fund that is not free to use. */
  tied: boolean;
  section: string;
}

export interface FinAheadHorizon {
  key: 'month' | 'quarter' | 'long';
  label: string;
  from: string;
  to: string;
}

export interface FinAheadDate {
  date: string;
  what: string;
  who: string;
  section: string;
  late: boolean;
  amount: number | null;
}

export interface FinAhead {
  today: string;
  horizons: FinAheadHorizon[];
  history: { from: string; all: number[]; free: number[] | null; cameIn: number[]; wentOut: number[] };
  events: FinAheadEvent[];
  dates: FinAheadDate[];
  freeReady: boolean;
  tiedToday: number;
  payWithinDays: number;
  safetyLine: number;
  safetyLineChosen: boolean;
  canSetUp: boolean;
}

export interface FinAheadSetup {
  freeFundIds: string[];
  safetyLine: number | null;
  payWithinDays: number;
  funds: { id: string; code: string; name: string }[];
}

/** The money map: since the year began, where money came from, which fund holds it, and what it was spent on. */
export interface FinMoneyMapGroup {
  code: string;
  name: string;
  amount: number;
  byFund: Record<string, number>;
  heads: { code: string; name: string; amount: number }[];
}

export interface FinMoneyMap {
  from: string;
  to: string;
  yearCode: string;
  opening: number;
  cameIn: number;
  wentOut: number;
  today: number;
  sources: FinMoneyMapGroup[];
  uses: FinMoneyMapGroup[];
  funds: { id: string; code: string; name: string; opening: number; cameIn: number; wentOut: number; today: number }[];
}

export type FinModuleCode = 'PTX' | 'WTR' | 'TRL' | 'UCH';

export interface FinPostingModule {
  code: FinModuleCode;
  name: string;
  linked: boolean;
  fundId: string | null;
  functionId: string | null;
  remittanceBankId: string | null;
  onlineBankId: string | null;
  waiting: number;
  unmapped: number;
}

export interface FinPostingRun {
  id: string;
  runAt: string;
  runBy: string;
  entries: number;
  vouchers: number;
  suspenseEntries: number;
  problems: string[];
}

export interface FinPostingSetup {
  beginDate: string | null;
  beginFixed: boolean;
  modules: FinPostingModule[];
  suspenseEntries: number;
  lastRun: FinPostingRun | null;
}

export interface FinControlRow {
  accountHeadId: string;
  accountCode: string;
  accountName: string;
  modules: string[];
  module: number;
  waiting: number;
  books: number;
  difference: number;
  agrees: boolean;
}

export interface FinControl {
  beginDate: string | null;
  rows: FinControlRow[];
  suspense: number;
  agrees: boolean;
}

/** A module record behind a voucher, or sitting in suspense. */
export interface FinSourceEntry {
  id: string;
  module: FinModuleCode;
  entryDate: string;
  group: string;
  reference: string | null;
  description: string | null;
  amount: number;
  voucherId: string | null;
  suspense: { sourceCode: string; amount: number }[];
}

export interface FinMapRow {
  sourceCode: string;
  label: string;
  accountHeadId: string | null;
  accountCode: string | null;
  accountName: string | null;
}

export interface FinBankAccount {
  id: string;
  bankName: string;
  branch: string | null;
  accountNumber: string;
  ifsc: string;
  accountHeadId: string;
  accountCode: string;
  accountName: string;
  fundId: string;
  fundName: string;
  isActive: boolean;
  label: string;
}

export interface FinClose {
  id: string;
  module: FinModuleCode;
  collector: string;
  closeDate: string;
  receiptCount: number;
  cash: number;
  cheques: number;
  online: number;
  cashShort: number;
}

export interface FinBankDeposit {
  id: string;
  module: FinModuleCode;
  remittanceNo: string;
  challanNo: string;
  bankName: string;
  depositDate: string;
  cash: number;
  instruments: number;
  total: number;
  variance: number;
  status: 'SUBMITTED' | 'CONFIRMED' | 'MISMATCH';
  preparedBy: string;
  creditDate: string | null;
  credited: number | null;
  confirmedBy: string | null;
  remark: string | null;
  closes: number;
  voucherId: string | null;
  voucherNo: string | null;
  canConfirm: boolean;
}

export interface FinOnlineReceipt {
  id: string;
  module: FinModuleCode;
  receiptNo: string;
  receiptDate: string;
  amount: number;
  paymentMode: string;
  channel: string;
  payer: string | null;
  gatewayRef: string | null;
}

export interface FinWaterDeposit {
  consumerNo: string;
  consumerName: string | null;
  address: string | null;
  held: number;
}

/** A deposit User Charges holds on a booked place or a road permit. */
export interface FinBookingDeposit {
  kind: string;
  number: string;
  title: string;
  organiser: string;
  endsAt: string;
  held: number;
}

export type FinDepositKind = 'EARNEST' | 'SECURITY' | 'RETENTION' | 'OTHER';

export interface FinDeposit {
  id: string;
  depositNo: string;
  kind: FinDepositKind;
  kindName: string;
  partyName: string;
  purpose: string;
  reference: string | null;
  amount: number;
  receivedOn: string;
  held: number;
  paidOut: number;
  waiting: number;
  status: 'AWAITING' | 'HELD' | 'CLOSED' | 'CANCELLED';
  receiptVoucherId: string;
  receiptVoucherNo: string;
  entries?: { kind: 'REFUND' | 'FORFEIT'; amount: number; date: string; reason: string; voucherId: string; voucherNo: string; voucherStatus: string; reversed: boolean }[];
}

// ---- money out ------------------------------------------------------------------------------------------------------

export type FinVendorStatus = 'PENDING' | 'ACTIVE' | 'BLOCKED';

export interface FinVendor {
  id: string;
  vendorNo: string;
  kind: string;
  kindName: string;
  name: string;
  pan: string | null;
  gstin: string | null;
  address: string | null;
  mobile: string | null;
  email: string | null;
  bankName: string | null;
  accountNumber: string | null;
  ifsc: string | null;
  tdsRuleId: string | null;
  tdsRuleName?: string | null;
  gstTds: boolean;
  status: FinVendorStatus;
  statusReason: string | null;
  changedBy: string;
  verifiedBy: string | null;
  verifiedAt: string | null;
  hasBank: boolean;
  can?: { edit: boolean; verify: boolean; block: boolean };
  verifyBlocker?: string | null;
}

export interface FinRule {
  id: string;
  code: string;
  name: string;
  category: 'INCOME_TAX' | 'GST_TDS' | 'LABOUR_CESS' | 'RETENTION' | 'OTHER';
  categoryName: string;
  section: string | null;
  basis: 'GROSS' | 'TAXABLE';
  rate: number;
  threshold: number;
  billTypes: string[];
  headId: string;
  accountCode: string;
  accountName: string;
  isActive: boolean;
}

export interface FinBillSetup {
  overspend: 'BLOCK' | 'ESCALATE' | 'OFF';
  creditorHead: { id: string; code: string; name: string } | null;
  checklist: { [billType: string]: string[] };
  billTypes: { id: string; name: string }[];
}

export interface FinBudget {
  id: string;
  yearId: string;
  yearCode: string;
  version: number;
  kind: 'ORIGINAL' | 'REVISED';
  status: 'DRAFT' | 'SUBMITTED' | 'COMMITTEE' | 'APPROVED' | 'SUPERSEDED';
  lines: number;
  income: number;
  expenditure: number;
  capital: number;
  preparedBy: string;
  committeeRef: string | null;
  committeeDate: string | null;
  councilRef: string | null;
  councilDate: string | null;
  remark: string | null;
  can: { edit: boolean; submit: boolean; committee: boolean; council: boolean; sendBack: boolean };
  blocker: string | null;
  loaded?: number;
}

export interface FinBudgetLine {
  id: string;
  fundId: string;
  fundCode: string;
  accountHeadId: string;
  accountCode: string;
  accountName: string;
  headType: FinHeadType;
  functionId: string;
  functionName: string;
  amount: number;
  note: string | null;
  actualSoFar: number;
  lastYear: number | null;
}

export interface FinPositionRow {
  fundId: string;
  fundCode: string;
  accountHeadId: string;
  accountCode: string;
  accountName: string;
  functionId: string;
  functionName: string;
  budget: number;
  moved: number;
  actual: number;
  committed: number;
  pending: number;
  available: number;
  usedPercent: number | null;
}

export interface FinPositionPage {
  items: FinPositionRow[];
  total: number;
  skip: number;
  limit: number;
  totals: { budget: number; moved: number; actual: number; committed: number; pending: number; available: number };
  yearId: string;
  yearCode: string;
  inForce: boolean;
  overspend: 'BLOCK' | 'ESCALATE' | 'OFF';
}

export interface FinMove {
  id: string;
  number: string;
  fundCode: string;
  from: string;
  to: string;
  amount: number;
  reason: string;
  status: 'SUBMITTED' | 'APPROVED' | 'REJECTED';
  requestedBy: string;
  decidedBy: string | null;
  remark: string | null;
  canDecide: boolean;
}

export interface FinCommitment {
  id: string;
  number: string;
  kind: 'WORK_ORDER' | 'PURCHASE_ORDER' | 'SANCTION';
  reference: string;
  vendorId: string;
  vendorName: string;
  fundId: string;
  fundCode: string;
  accountHeadId: string;
  accountCode: string;
  accountName: string;
  functionId: string;
  functionName: string;
  amount: number;
  billed: number;
  remaining: number;
  orderDate: string;
  description: string;
  status: 'OPEN' | 'CLOSED';
  closeReason: string | null;
  overBudgetReason: string | null;
  createdBy: string;
}

export type FinBillType = 'WORKS' | 'SUPPLY' | 'LEGAL' | 'ENERGY' | 'SCHEME' | 'IMPREST' | 'OTHER';
export type FinBillStatus = 'DRAFT' | 'SUBMITTED' | 'RETURNED' | 'PASSED' | 'CANCELLED';
export type FinPaymentStatus = 'NOT_DUE' | 'TO_PAY' | 'IN_PAYMENT' | 'PAID' | 'SETTLED';

export interface FinBillRow {
  id: string;
  billNo: string;
  billType: FinBillType;
  typeName: string;
  vendorId: string;
  vendorName: string;
  fundId: string;
  fundCode: string;
  invoiceNo: string;
  invoiceDate: string;
  receivedDate: string;
  narration: string;
  gross: number;
  net: number;
  status: FinBillStatus;
  paymentStatus: FinPaymentStatus;
  preparedBy: string;
  daysWaiting: number;
}

export interface FinBillDeduction {
  ruleId: string;
  code: string;
  name: string;
  category: string;
  rate: number;
  base: number;
  computed: number;
  amount: number;
}

export interface FinBudgetCheck {
  accountCode: string;
  accountName: string;
  functionName: string;
  wanted: number;
  available: number;
  short: number;
}

export interface FinBill extends FinBillRow {
  vendor: FinVendor;
  fundName: string;
  gstAmount: number;
  deducted: number;
  recovered: number;
  grnRef: string | null;
  documentRef: string | null;
  commitmentId: string | null;
  imprestId: string | null;
  order: { number: string; reference: string; amount: number } | null;
  lines: { accountHeadId: string; accountCode: string; accountName: string; functionId: string; functionName: string; wardId: string | null; wardLabel: string | null; amount: number; description: string | null }[];
  deductions: FinBillDeduction[];
  recoveries: { advanceId: string; number: string; amount: number }[];
  adjustReason: string | null;
  overBudgetReason: string | null;
  returnReason: string | null;
  checklist: string[];
  confirmed: string[];
  passedBy: string | null;
  passedAt: string | null;
  voucher: { id: string; number: string; reversed: boolean } | null;
  payment: { id: string; number: string; item: string; status: string; utr: string | null; paidOn: string | null; failureReason: string | null } | null;
  budget: FinBudgetCheck[];
  overBudget: boolean;
  history: { action: string; by: string; at: string; detail: any }[];
  blocker: string | null;
  can: { edit: boolean; submit: boolean; discard: boolean; pass: boolean; return: boolean };
}

/** Goods the stores accepted and no bill pays for yet. */
export interface FinGoods { receiptNo: string; cameOn: string; challanNo: string; value: number; gst: number; penalty: number; lateDays: number }

export interface FinBillPreview {
  gross: number;
  net: number;
  deducted: number;
  recovered: number;
  deductions: FinBillDeduction[];
  recoveries: { advanceId: string; number: string; free: number; suggested: number; amount: number }[];
  changed: boolean;
  overspend: 'BLOCK' | 'ESCALATE' | 'OFF';
  budget: FinBudgetCheck[];
  order: string | null;
  /** What the stores say about a bill for goods they ordered. */
  goods?: { orderNo: string; receipts: string[]; accepted: number; difference: number | null; penalty: number; lateDays: number; ruleId: string | null; problem: string | null } | null;
  checklist: string[];
}

export type FinAdvanceKind = 'MOBILISATION' | 'SUPPLIER' | 'STAFF' | 'IMPREST';

export interface FinAdvance {
  id: string;
  number: string;
  kind: FinAdvanceKind;
  kindName: string;
  vendorId: string;
  vendorName: string;
  fundId: string;
  fundCode: string;
  functionName: string;
  accountCode: string;
  accountName: string;
  amount: number;
  recoveryPercent: number;
  purpose: string;
  reference: string | null;
  dueDate: string | null;
  status: 'REQUESTED' | 'APPROVED' | 'REJECTED';
  state: 'REQUESTED' | 'REJECTED' | 'TO_PAY' | 'OUTSTANDING' | 'CLOSED';
  paid: number;
  recovered: number;
  waiting: number;
  outstanding: number;
  overdue: boolean;
  requestedBy: string;
  decidedBy: string | null;
  remark: string | null;
  recoveries?: { amount: number; date: string; billId: string | null; from: string; status: string; voucherId: string | null; voucherNo: string | null }[];
  payment?: { id: string; number: string; status: string; utr: string | null; paidOn: string | null } | null;
  blocker?: string | null;
  can?: { approve: boolean; reject: boolean; receive: boolean };
}

export type FinPayKind = 'BILL' | 'ADVANCE' | 'DEDUCTION' | 'REFUND' | 'SALARY' | 'PAYDED' | 'LOANPRIN' | 'LOANINT' | 'GSTTAX' | 'BONDPRIN' | 'BONDINT' | 'LABCESS';

export interface FinPayable {
  kind: FinPayKind;
  refId: string;
  reference: string;
  payee: string;
  detail: string;
  amount: number;
  date: string;
  fundId: string;
  fundCode: string;
  accountNumber: string | null;
  ifsc: string | null;
  needsPayee: boolean;
  problem: string | null;
}

export interface FinPayingBank {
  id: string;
  label: string;
  fundId: string;
  fundCode: string;
  balance: number;
  ordered: number;
  free: number;
}

export interface FinPaymentRow {
  id: string;
  paymentNo: string;
  bankLabel: string;
  fundCode: string;
  mode: 'E_PAYMENT' | 'CHEQUE' | 'TREASURY';
  instrumentNo: string | null;
  narration: string;
  total: number;
  status: 'PREPARED' | 'APPROVED' | 'REJECTED' | 'CANCELLED' | 'COMPLETED';
  preparedBy: string;
  preparedAt: string;
  decidedBy: string | null;
  remark: string | null;
  count: number;
  payees: string;
  paid: number;
  failed: number;
  waiting: number;
}

export interface FinPaymentItem {
  id: string;
  kind: FinPayKind;
  kindName: string;
  refId: string;
  reference: string;
  payeeName: string;
  accountNumber: string | null;
  ifsc: string | null;
  amount: number;
  status: 'PENDING' | 'PAID' | 'FAILED' | 'DROPPED';
  utr: string | null;
  paidOn: string | null;
  failureReason: string | null;
  voucherId: string | null;
  voucherNo: string | null;
}

export interface FinPayment extends FinPaymentRow {
  items: FinPaymentItem[];
  blocker: string | null;
  can: { approve: boolean; reject: boolean; cancel: boolean; record: boolean; file: boolean };
  postedVoucherNo?: string | null;
}

export interface FinDeductionEntry {
  id: string;
  billId: string;
  billNo: string;
  passedOn: string;
  vendorName: string;
  pan: string | null;
  name: string;
  categoryName: string;
  section: string | null;
  base: number;
  rate: number;
  amount: number;
  state: 'HELD' | 'KEPT' | 'REMITTED' | 'TO_REMIT';
  challan: string | null;
  remittedOn: string | null;
}

// ---- banking and closing ----------------------------------------------------------------------------------------------------

export interface FinReconAccount {
  id: string; bankName: string; accountNumber: string; accountName: string; accountCode: string; fundName: string; fundId: string; label: string;
  statementsFrom: string | null; statementsTo: string | null; statementBalance: number | null; bookBalance: number;
  unmatchedLines: number; unmatchedEntries: number; reconciledTo: string | null; waitingId: string | null;
}
export interface FinStatement {
  id: string; from: string; to: string; openingBalance: number; closingBalance: number; lines: number; fileName: string | null;
  importedBy: string; importedAt: string; isLatest: boolean; matchedLines?: number;
}
export interface FinBankLine {
  id: string; date: string; amount: number; description: string; reference: string | null;
  voucher?: { id: string; number: string; status: string } | null;
}
export interface FinBankEntry { id: string; date: string; amount: number; voucherId: string; voucherNo: string; narration: string; reference: string | null; }
export interface FinBankMatchGroup {
  groupId: string; rule: string; matchedBy: string; matchedAt: string; date: string; amount: number; locked: boolean;
  lines: FinBankLine[]; entries: FinBankEntry[];
}
export interface FinReconFigures {
  asOf: string; statementBalance: number; bookBalance: number; depositsNotCredited: number; paymentsNotPresented: number;
  bankCreditsNotBooked: number; bankDebitsNotBooked: number; expected: number; unexplained: number;
}
export interface FinReconPosition extends FinReconFigures { outstandingEntries: number; outstandingLines: number; canPrepare: boolean; blocker: string | null; }
export interface FinReconciliation {
  id: string; number: string; bankAccountId: string; bankLabel: string; asOf: string; statementBalance: number; bookBalance: number;
  note: string | null; status: string; preparedBy: string; preparedAt: string; decidedBy: string | null; decidedAt: string | null;
  remark: string | null; canApprove: boolean; canReject: boolean; canWithdraw: boolean; blocker: string | null;
  figures?: FinReconFigures & { entries: FinBankEntry[]; lines: FinBankLine[] }; booksChanged?: boolean;
}

export interface FinCheck { key: string; label: string; ok: boolean; blocking: boolean; detail: string; count: number; section: string; }
export interface FinMonthView {
  id: string; month: string; startDate: string; endDate: string; status: string; changedBy: string | null; changedAt: string | null;
  reason: string | null; checks: FinCheck[]; canClose: boolean; canReopen: boolean;
}
export interface FinCloseSetup { requireReconciliation: boolean; billCutoff: string; provisionHead: { id: string; code: string; name: string } | null; }
export interface FinAccrual {
  id: string; kind: string; voucherId: string; number: string; voucherDate: string; narration: string; total: number; status: string;
  reverseOn: string; billNo: string | null; reversal: { id: string; number: string } | null;
}
export interface FinProvisionBill {
  id: string; billNo: string; vendorName: string; narration: string; invoiceDate: string; receivedDate: string; amount: number; status: string;
}
export interface FinFundResult { fundId: string; fundCode: string; fundName: string; income: number; expense: number; surplus: number; }
export interface FinYearClose {
  id: string; status: string; note: string | null; figures: FinFundResult[]; preparedBy: string; preparedAt: string; decidedBy: string | null;
  decidedAt: string | null; remark: string | null; canApprove: boolean; canReject: boolean; canReopen: boolean; blocker: string | null;
}
export interface FinYearView {
  id: string; code: string; startDate: string; endDate: string; closed: boolean; billCutoff: string; checks: FinCheck[];
  figures: FinFundResult[]; openOrders: number; carriedOrders: number; close: FinYearClose | null; canPrepare: boolean;
  /** What each office earned and spent, and how it stands with the others; empty where offices keep no accounts. */
  offices?: { id: string; name: string; income: number; expense: number; withOthers: number }[];
}

export interface FinStatementAmount { label?: string; current: number; previous: number; strong?: boolean; }
export interface FinStatementAccount { id: string; code: string; name: string; current: number; previous: number; }
export interface FinStatementRow { code: string; name: string; current: number; previous: number; accounts: FinStatementAccount[]; }
export interface FinStatementSection { key: string; label: string; rows: FinStatementRow[]; total: FinStatementAmount; }
export interface FinReport {
  kind: string; title: string; yearId: string; yearCode: string; from: string; to: string; fundName: string; closed: boolean; officeName?: string | null;
  columns: string[]; hasPrevious: boolean; notes: string; warning: string | null; sample: boolean;
  sections: FinStatementSection[]; totals: FinStatementAmount[]; check: { ok: boolean; text: string } | null;
}
export interface FinCashFlowSetup { investing: { code: string; name: string }[]; financing: { code: string; name: string }[]; nonCash: { code: string; name: string }[]; }

