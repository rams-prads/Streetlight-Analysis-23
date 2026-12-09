import { Component, OnInit, effect, signal, untracked } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinRecord } from '../dialogs/record-panel/fin-record-panel.component';
import { FinPanelsComponent } from './fin-register-panels.component';
import { FinRegisterScreen } from './fin-register-screen';
import { FinColumn, FinTableComponent } from './fin-table.component';
import { FinTabsComponent } from './fin-tabs.component';

/** The last day of the month before today. */
function lastMonthEnd(): string {
  const now = new Date();
  const end = new Date(now.getFullYear(), now.getMonth(), 0);
  return `${end.getFullYear()}-${String(end.getMonth() + 1).padStart(2, '0')}-${String(end.getDate()).padStart(2, '0')}`;
}

/** Loans and investments (FIN-F17): schedules, repayments through Payments, money received back and interest accrued. */
@Component({
  selector: 'app-fin-borrowings',
  standalone: true,
  imports: [IconComponent, PtxOutcomeComponent, FinTableComponent, FinPanelsComponent, FinTabsComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <div class="fin-switches">
      <app-fin-tabs [tabs]="tabs" [(value)]="tab" label="Loans or investments" />
      @if (can('treasury.manage')) {
        <div class="pj-btn-row">
          <button type="button" class="pj-btn pj-btn-tertiary" (click)="accounts()">Interest accounts</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="accrue()">Accrue interest</button>
          <button type="button" class="pj-btn pj-btn-main" (click)="tab() === 'loans' ? newLoan() : newInvestment()"><app-icon name="ri-add-line" [size]="18"></app-icon> {{ tab() === 'loans' ? 'Record a loan' : 'Record an investment' }}</button>
        </div>
      }
    </div>
    @if (tab() === 'loans') {
      <app-fin-table [register]="loans" [columns]="loanColumns" label="Loans" placeholder="Number, lender or sanction" one="loan" many="loans" icon="ri-exchange-funds-line"
        emptyHeading="No loans recorded" (chosen)="show('loans', $event)" />
    } @else {
      <app-fin-table [register]="investments" [columns]="investmentColumns" label="Investments" placeholder="Number, bank or receipt" one="investment" many="investments" icon="ri-safe-2-line"
        emptyHeading="No investments recorded" (chosen)="show('investments', $event)" />
    }
    <app-fin-panels [screen]="this" [describe]="describe" />
  `,
})
export class FinBorrowingsComponent extends FinRegisterScreen implements OnInit {
  readonly tabs = [{ id: 'loans', label: 'Loans' }, { id: 'investments', label: 'Investments' }];
  readonly tab = signal('loans');
  readonly loans = this.register('/loans');
  readonly investments = this.register('/investments');

  readonly loanColumns: FinColumn[] = [
    { head: 'Lender', text: (x) => x.lender, sub: (x) => `${x.loanNo} · ${x.rate}% · ${x.fundCode}` },
    { head: 'Borrowed', num: true, hide: 'md', text: (x) => this.money(x.principal) },
    { head: 'Outstanding', num: true, text: (x) => this.money(x.outstanding) },
    { head: 'Next due', hide: 'lg', text: (x) => (x.nextDue ? this.date(x.nextDue) : '—') },
    { head: 'Status', tag: (x) => (x.state !== 'posted' ? this.stateTag(x.state) : x.overdue ? { tone: 'problem', text: `${x.overdue} overdue` } : x.outstanding ? { tone: 'done', text: 'Being repaid' } : { tone: 'neutral', text: 'Repaid' }) },
  ];
  readonly investmentColumns: FinColumn[] = [
    { head: 'Invested with', text: (x) => x.institution, sub: (x) => `${x.investmentNo} · ${x.reference} · ${x.rate}%` },
    { head: 'Amount', num: true, hide: 'md', text: (x) => this.money(x.amount) },
    { head: 'Still invested', num: true, text: (x) => this.money(x.held) },
    { head: 'Matures', hide: 'lg', text: (x) => this.date(x.maturesOn) },
    { head: 'Status', tag: (x) => (x.state !== 'posted' ? this.stateTag(x.state) : x.waiting ? { tone: 'pending', text: 'Receipt waiting' } : x.matured ? { tone: 'problem', text: 'Matured' } : x.held ? { tone: 'done', text: 'Invested' } : { tone: 'neutral', text: 'Closed' }) },
  ];

  private kind = 'loans';

  constructor() {
    super();
    effect(() => {
      const tab = this.tab();
      untracked(() => (tab === 'loans' ? this.loans.load() : this.investments.load()));
    });
  }

  ngOnInit(): void {
    this.loadChoices();
  }

  refresh(): void {
    if (this.tab() === 'loans') this.loans.load();
    else this.investments.load();
  }

  show(kind: string, row: any): void {
    this.kind = kind;
    this.openRecord(`/${kind}/${row.id}`);
  }

  readonly describe = (x: any): FinRecord => (this.kind === 'loans' ? this.loan(x) : this.investment(x));

  private loan(x: any): FinRecord {
    return {
      heading: x.loanNo, tag: x.state !== 'posted' ? this.stateTag(x.state) : { tone: 'done', text: 'In the books' },
      rows: [
        { label: 'Outstanding', value: this.money(x.outstanding) }, { label: 'Lender', value: x.lender }, { label: 'Sanction', value: x.sanctionRef },
        { label: 'Borrowed', value: `${this.money(x.principal)} on ${this.date(x.drawnOn)} at ${x.rate}%` }, { label: 'Repaid', value: this.money(x.repaid) },
        { label: 'Interest paid', value: this.money(x.interestPaid) }, { label: 'Loan account', value: x.loanAccount }, { label: 'Interest account', value: x.interestAccount },
      ],
      lists: [{ title: 'Repayment schedule', items: x.schedule.map((d: any) => ({
        title: `${d.number}. Due ${this.date(d.dueOn)}`, sub: `Principal ${this.money(d.principal)} · interest ${this.money(d.interest)}`,
        amount: this.money(d.principal + d.interest), tag: d.principalStatus ? this.payTag(d.principalStatus) : null,
      })) }],
      note: 'Instalments appear in Payments a month before they fall due.',
      actions: x.voucher ? [{ label: 'Open the voucher', open: () => this.openVoucher(x.voucher.id) }] : [],
    };
  }

  private investment(x: any): FinRecord {
    const receiptFields = () => [
      { key: 'receivedOn', label: 'Received on', type: 'date' as const, max: this.today },
      { key: 'principal', label: 'Principal returned (₹)', type: 'number' as const },
      { key: 'interest', label: 'Interest received (₹)', type: 'number' as const },
      { key: 'bankAccountId', label: 'Received into', type: 'select' as const, options: this.banks() },
    ];
    const today = this.today;
    return {
      heading: x.investmentNo, tag: x.state !== 'posted' ? this.stateTag(x.state) : { tone: 'done', text: 'In the books' },
      rows: [
        { label: 'Still invested', value: this.money(x.held) }, { label: 'With', value: x.institution }, { label: 'Receipt', value: x.reference },
        { label: 'Invested', value: `${this.money(x.amount)} on ${this.date(x.investedOn)} at ${x.rate}%` }, { label: 'Matures', value: this.date(x.maturesOn) },
        { label: 'Interest received', value: this.money(x.interestReceived) },
      ],
      lists: [{ title: 'Received', empty: 'Nothing received yet.', items: x.receipts.map((r: any) => ({ title: this.date(r.date), sub: `Principal ${this.money(r.principal)} · interest ${this.money(r.interest)}`, amount: this.money(r.principal + r.interest), tag: this.stateTag(r.state), voucher: r.voucher })) }],
      actions: x.can.receive ? [{ label: 'Record money received', main: true, open: () => this.openForm({
        heading: 'Money received on the investment', submit: 'Send for approval', note: x.institution,
        get fields() { return receiptFields(); },
        values: { receivedOn: today, principal: 0, interest: 0 },
        send: (v) => this.post(`/investments/${x.id}/receipts`, v), done: () => 'The receipt was sent for approval.',
      }) }] : [],
    };
  }

  newLoan(): void {
    const fields = () => [
      { key: 'lender', label: 'Lender' }, { key: 'sanctionRef', label: 'Sanction' },
      { key: 'fundId', label: 'Fund', type: 'select' as const, options: this.funds() }, { key: 'functionId', label: 'Function', type: 'select' as const, options: this.functions() },
      { key: 'loanHeadId', label: 'Loan account', type: 'head' as const, query: { headType: 'LIABILITY' } },
      { key: 'interestHeadId', label: 'Interest expense account', type: 'head' as const, query: { headType: 'EXPENSE' } },
      { key: 'principal', label: 'Principal (₹)', type: 'number' as const, hint: 'For an old loan, what is still owed' }, { key: 'rate', label: 'Interest a year (%)', type: 'number' as const },
      { key: 'drawnOn', label: 'Drawn on', type: 'date' as const, max: this.today }, { key: 'instalments', label: 'Number of instalments', type: 'number' as const },
      { key: 'everyMonths', label: 'One every', type: 'select' as const, options: [{ value: '1', label: 'Month' }, { value: '3', label: 'Quarter' }, { value: '6', label: 'Half year' }, { value: '12', label: 'Year' }] },
      { key: 'firstDue', label: 'First instalment due', type: 'date' as const },
      { key: 'bankAccountId', label: 'Received into', type: 'select' as const, optional: true, hint: 'Leave empty if it is already in the opening balances', options: this.banks() },
    ];
    this.openForm({
      heading: 'Record a loan', submit: 'Record', get fields() { return fields(); },
      send: (v) => this.post('/loans', { ...v, everyMonths: Number(v['everyMonths']), instalments: Number(v['instalments']) }),
      done: (x: any) => `${x.loanNo} is recorded with its schedule.`,
    });
  }

  newInvestment(): void {
    const fields = () => [
      { key: 'institution', label: 'Bank or institution' }, { key: 'reference', label: 'Deposit receipt or security number' },
      { key: 'bankAccountId', label: 'Paid from', type: 'select' as const, options: this.banks() }, { key: 'functionId', label: 'Function', type: 'select' as const, options: this.functions() },
      { key: 'headId', label: 'Investment account', type: 'head' as const, query: { headType: 'ASSET' } },
      { key: 'incomeHeadId', label: 'Interest income account', type: 'head' as const, query: { headType: 'INCOME' } },
      { key: 'amount', label: 'Amount (₹)', type: 'number' as const }, { key: 'rate', label: 'Interest a year (%)', type: 'number' as const },
      { key: 'investedOn', label: 'Invested on', type: 'date' as const, max: this.today }, { key: 'maturesOn', label: 'Matures on', type: 'date' as const },
      { key: 'alreadyInBooks', label: 'Already in the opening balances (no voucher)', type: 'checkbox' as const },
    ];
    this.openForm({ heading: 'Record an investment', submit: 'Record', get fields() { return fields(); }, send: (v) => this.post('/investments', v), done: (x: any) => `${x.investmentNo} is recorded.` });
  }

  accrue(): void {
    this.openForm({
      heading: 'Accrue interest', submit: 'Send for approval', note: 'Interest run and unpaid on loans, and earned and not received on investments. It is undone on the 1st of the next month.',
      fields: [{ key: 'on', label: 'Up to the month end', type: 'date', max: this.today }], values: { on: lastMonthEnd() },
      send: (v) => this.post('/treasury/accrue', v), done: (r: any) => `Interest accrual sent for approval (${r.numbers.join(', ')}).`,
    });
  }

  accounts(): void {
    this.fin.get<any>('/treasury/setup').subscribe({
      next: (s) => this.openForm({
        heading: 'Interest accounts', submit: 'Save',
        fields: [
          { key: 'interestPayableHeadId', label: 'Interest owed', type: 'head', query: { headType: 'LIABILITY' } },
          { key: 'interestReceivableHeadId', label: 'Interest earned, not received', type: 'head', query: { headType: 'ASSET' } },
        ],
        values: { interestPayableHeadId: s.interestPayableHead, interestReceivableHeadId: s.interestReceivableHead },
        send: (v) => this.put('/treasury/setup', v), done: () => 'The accounts are saved.',
      }),
      error: (e) => this.failed(e),
    });
  }
}
