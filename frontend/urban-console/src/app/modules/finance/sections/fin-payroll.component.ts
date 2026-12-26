import { Component, OnInit, signal } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjSummaryRow, SummaryListComponent } from '../../../shared/ui';
import { PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinRecord } from '../dialogs/record-panel/fin-record-panel.component';
import { FinPayrollSetupComponent } from '../dialogs/payroll-setup/fin-payroll-setup.component';
import { monthName } from '../fin-utils';
import { FinPanelsComponent } from './fin-register-panels.component';
import { FinRegisterScreen } from './fin-register-screen';
import { FinColumn, FinTableComponent } from './fin-table.component';
import { FinTabsComponent } from './fin-tabs.component';

/** Payroll (FIN-F15): runs sent by Payroll, checked against the establishment budget, passed into the books and paid. */
@Component({
  selector: 'app-fin-payroll',
  standalone: true,
  imports: [IconComponent, PtxOutcomeComponent, SummaryListComponent, FinTableComponent, FinPanelsComponent, FinTabsComponent, FinPayrollSetupComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <div class="fin-switches">
      <app-fin-tabs [tabs]="tabs" [(value)]="tab" label="Part of payroll" />
      @if (tab() === 'runs' && can('payroll.load')) { <button type="button" class="pj-btn pj-btn-main" (click)="load()"><app-icon name="ri-upload-2-line" [size]="18"></app-icon> Load a run</button> }
      @if (tab() === 'setup' && can('payroll.setup')) { <button type="button" class="pj-btn pj-btn-main" (click)="setupOpen.set(true)">Change</button> }
    </div>
    @if (tab() === 'runs') {
      <app-fin-table [register]="list" [columns]="columns" label="Payroll runs" placeholder="Number, month or payroll reference" one="run" many="runs" icon="ri-team-line"
        emptyHeading="No payroll runs" emptyText="Load the file Payroll sends for a month." (chosen)="openRecord('/payroll/runs/' + $event.id)" />
    } @else {
      <section class="ptx-home-panel fin-pad fin-narrow" aria-label="Payroll accounts"><pj-summary-list [rows]="setupRows()" /></section>
    }
    <app-fin-panels [screen]="this" [describe]="describe" />
    <app-fin-payroll-setup [setup]="setup()" [open]="setupOpen()" (closed)="setupOpen.set(false)" (saved)="saved('The payroll accounts are saved.')" />
  `,
})
export class FinPayrollComponent extends FinRegisterScreen implements OnInit {
  readonly tabs = [{ id: 'runs', label: 'Runs' }, { id: 'setup', label: 'Accounts and deductions' }];
  readonly tab = signal('runs');
  readonly setup = signal<any>(null);
  readonly setupOpen = signal(false);
  readonly setupRows = signal<PjSummaryRow[]>([]);
  readonly list = this.register('/payroll/runs');
  readonly columns: FinColumn[] = [
    { head: 'Run', text: (r) => `${monthName(r.month)} · ${r.fundCode}`, sub: (r) => `${r.runNo} · ${r.reference}` },
    { head: 'Employees', num: true, hide: 'lg', text: (r) => String(r.employees) },
    { head: 'Gross and employer', num: true, hide: 'md', text: (r) => this.money(r.earnings + r.employer) },
    { head: 'Net pay', num: true, text: (r) => this.money(r.net) },
    { head: 'Status', tag: (r) => this.runTag(r.status) },
  ];

  ngOnInit(): void {
    this.loadChoices();
    this.list.load();
    this.loadSetup();
  }

  refresh(): void {
    this.list.load();
    this.loadSetup();
  }

  private loadSetup(): void {
    this.fin.get<any>('/payroll/setup').subscribe({
      next: (s) => {
        this.setup.set(s);
        this.setupRows.set([
          { label: 'Salaries are owed in', value: s.salaryPayableHead ? `${s.salaryPayableHead.code} ${s.salaryPayableHead.name}` : 'Not chosen' },
          ...s.deductions.map((d: any) => ({ label: `${d.code}: ${d.name}`, value: `${d.head?.code} ${d.head?.name}${d.remit ? ` · paid to ${d.payee}` : ' · kept in the books'}` })),
        ]);
      },
      error: (e) => this.failed(e),
    });
  }

  private runTag(status: string) {
    if (status === 'PASSED') return { tone: 'done' as const, text: 'Passed' };
    if (status === 'SUBMITTED') return { tone: 'pending' as const, text: 'Waiting to be passed' };
    return { tone: 'neutral' as const, text: 'Sent back' };
  }

  load(): void {
    this.openForm({
      heading: 'Load a payroll run', submit: 'Check and load',
      note: 'First line of the file: type,function,account,amount,employeeNo,name,bankAccount,ifsc,functionary,office. The last two may be left out, or blank. Types: EARNING, EMPLOYER, DEDUCTION (a deduction code or an advance number) and NET (one row per employee). Payroll (Module 8) is not connected yet.',
      get fields() { return fields(); },
      send: (v) => this.post('/payroll/runs', v),
      done: (r: any) => `Run ${r.runNo} is loaded and waiting to be passed.`,
    });
    const fields = () => [
      { key: 'month', label: 'Month', type: 'month' as const }, { key: 'fundId', label: 'Fund', type: 'select' as const, options: this.funds() },
      { key: 'reference', label: 'Payroll’s run number' }, { key: 'csv', label: 'Payroll file (CSV)', type: 'csv' as const },
      { key: 'overBudgetReason', label: 'If beyond the budget, why', optional: true },
    ];
  }

  readonly describe = (r: any): FinRecord => ({
    heading: r.runNo,
    tag: this.runTag(r.status),
    warnings: [
      ...(r.blocker ? [r.blocker] : []),
      ...r.budget.map((b: any) => `${b.accountName} (${b.functionName}) is short of budget by ${this.money(b.short)}.`),
    ],
    rows: [
      { label: 'Net pay', value: this.money(r.net) }, { label: 'Month', value: monthName(r.month) }, { label: 'Payroll reference', value: r.reference },
      { label: 'Earnings', value: this.money(r.earnings) }, { label: 'Employer contributions', value: this.money(r.employer) },
      { label: 'Deductions', value: this.money(r.deductions) }, { label: 'Loaded by', value: this.who(r.loadedBy) },
      ...(r.passedBy ? [{ label: 'Passed by', value: this.who(r.passedBy) }] : []),
      ...(r.returnReason ? [{ label: 'Sent back because', value: r.returnReason }] : []),
    ],
    lists: [
      { title: 'Charged and deducted', items: r.lines.map((x: any) => ({ title: x.kind === 'DEDUCTION' ? `Less ${x.code}` : x.accountName, sub: `${x.accountCode} · ${x.functionName}${x.functionaryName ? ' · ' + x.functionaryName : ''}${x.officeName ? ' · ' + x.officeName : ''}${x.kind === 'EMPLOYER' ? ' · employer' : ''}`, amount: this.money(x.amount) })) },
      { title: 'Employees', items: r.people.map((p: any) => ({ title: p.name, sub: `${p.employeeNo} · ${p.account} · ${p.ifsc}${p.payment?.utr ? ' · ' + p.payment.utr : ''}`, amount: this.money(p.amount), tag: r.status === 'PASSED' ? this.payTag(p.payment?.status) : null })) },
      { title: 'To be paid over', items: r.dues.map((d: any) => ({ title: d.name, sub: d.payee, amount: this.money(d.amount), tag: this.payTag(d.payment?.status) })) },
    ],
    note: r.status === 'PASSED' ? 'Salaries and deductions are paid through Payments. The confirmation tells Payroll who was paid, and when.' : '',
    actions: [
      ...(r.can.pass ? [{ label: 'Pass into the books', main: true, run: () => this.post(`/payroll/runs/${r.id}/pass`) }] : []),
      ...(r.can.return ? [{ label: 'Send back', ask: 'What Payroll should correct', run: (reason: string) => this.post(`/payroll/runs/${r.id}/return`, { reason }) }] : []),
      ...(r.status === 'PASSED' ? [{ label: 'Payment confirmation', download: { path: `/payroll/runs/${r.id}/confirmation`, name: `payment-confirmation-${r.month}.csv` } }] : []),
      ...(r.voucher ? [{ label: 'Open the voucher', open: () => this.openVoucher(r.voucher.id) }] : []),
    ],
  });
}
