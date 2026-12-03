/** Module 4 (Finance & Accounting) shapes, as /api/v1/fin returns them. */

export interface FinAccess {
  permissions: string[];
  username: string;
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

export type FinVoucherType = 'JOURNAL' | 'RECEIPT' | 'PAYMENT' | 'CONTRA' | 'OPENING';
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
  sourceModule: string;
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
  debit: number;
  credit: number;
  narration: string | null;
}

export interface FinVoucher extends FinVoucherRow {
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
}

export interface FinDashboard {
  today: string;
  chartSource: string;
  setup: { hasChart: boolean; yearCode: string | null; openingPosted: boolean };
  work?: { toApprove: number; mySent: number; myDrafts: number; myRejected: number };
  monthsToClose?: string[];
  money?: { held: number; receivedThisMonth: number; paidThisMonth: number };
}
