import { Component, OnInit, computed, effect, signal, untracked } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { inject } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjTone, SkeletonComponent, TagComponent } from '../../../shared/ui';
import { PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinRecord } from '../dialogs/record-panel/fin-record-panel.component';
import { FinPanelsComponent } from './fin-register-panels.component';
import { FinRegisterScreen } from './fin-register-screen';
import { FinColumn, FinTableComponent } from './fin-table.component';
import { FinTabsComponent } from './fin-tabs.component';

export interface StaffScheme {
  id: string; code: string; name: string; isActive: boolean; held: number; promised: number; free: number;
  lastValued: { asOn: string; amount: number; basis: string; state: string } | null;
  liabilityHead: { id: string; code: string; name: string }; expenseHead: { id: string; code: string; name: string };
}

const STAGE: Record<string, { tone: PjTone; text: string }> = {
  REQUESTED: { tone: 'pending', text: 'Waiting for approval' }, APPROVED: { tone: 'pending', text: 'To be paid' }, PAYING: { tone: 'pending', text: 'On a payment order' },
  PAID: { tone: 'done', text: 'Paid' }, REFUSED: { tone: 'problem', text: 'Refused' },
};

/** How much of what is set aside is promised already, as a share of 100; all of it once claims reach or pass what is held. */
export function promisedShare(s: Pick<StaffScheme, 'held' | 'promised'>): number {
  if (s.promised <= 0) return 0;
  return s.held <= 0 ? 100 : Math.min(100, Math.round((s.promised / s.held) * 1000) / 10);
}

/** Pension and leave (FIN-FR-015): what is set aside for staff, the valuations behind it, and claims paid from it. */
@Component({
  selector: 'app-fin-staff-liabilities',
  standalone: true,
  imports: [IconComponent, TagComponent, SkeletonComponent, PtxOutcomeComponent, FinTableComponent, FinTabsComponent, FinPanelsComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    @if (schemes(); as list) {
      <ul class="fo-schemes" aria-label="What is set aside">
        @for (s of list; track s.id) {
          <li class="fo-scheme">
            <h2>{{ s.name }}</h2>
            <p class="fo-held">{{ money(s.held) }} <small>set aside</small></p>
            <div class="fo-share" aria-hidden="true">@if (share(s); as w) { <i class="fo-promised" [style.width.%]="w"></i> }@if (share(s) < 100 && s.held > 0) { <i class="fo-free" [style.flex]="1"></i> }</div>
            <dl>
              <div><dt><i class="fo-promised" aria-hidden="true"></i> Promised to staff</dt><dd>{{ money(s.promised) }}</dd></div>
              <div><dt><i class="fo-free" aria-hidden="true"></i> Free for new claims</dt><dd>{{ money(s.free) }}</dd></div>
            </dl>
            <span class="fin-note">@if (s.lastValued; as v) { Valued at {{ money(v.amount) }} on {{ date(v.asOn) }}, from {{ lower(v.basis) }} } @else { Never valued }</span>
            @if (s.lastValued?.state === 'waiting') { <pj-tag tone="pending">Valuation waiting for approval</pj-tag> }
          </li>
        } @empty { <li class="fo-scheme"><h2>No scheme yet</h2><span class="fin-note">Add pension and leave under Schemes, each with its own liability account.</span></li> }
      </ul>
    } @else { <pj-skeleton shape="block" height="11rem" /> }
    <div class="fin-switches">
      <app-fin-tabs [tabs]="tabs" [(value)]="tab" label="Part of pension and leave" />
      <div class="pj-btn-row">
        @if (tab() === 'claims' && can('payroll.load') && active().length) { <button type="button" class="pj-btn pj-btn-main" (click)="claim()"><app-icon name="ri-add-line" [size]="18"></app-icon> Enter a claim</button> }
        @if (tab() === 'valuations' && can('payroll.load') && active().length) { <button type="button" class="pj-btn pj-btn-main" (click)="value()"><app-icon name="ri-add-line" [size]="18"></app-icon> Enter a valuation</button> }
        @if (tab() === 'schemes' && can('payroll.setup')) { <button type="button" class="pj-btn pj-btn-main" (click)="scheme(null)"><app-icon name="ri-add-line" [size]="18"></app-icon> Add a scheme</button> }
      </div>
    </div>
    @if (tab() === 'claims') {
      <app-fin-table [register]="claims" [columns]="claimColumns" label="Claims" placeholder="Name, employee or claim number" one="claim" many="claims" icon="ri-user-heart-line"
        emptyHeading="No claims yet" emptyText="A pension, gratuity or leave payment starts as a claim with its sanction order." (chosen)="openRecord('/staff-liabilities/claims/' + $event.id)" />
    } @else if (tab() === 'valuations') {
      <app-fin-table [register]="valuations" [columns]="valuationColumns" label="Valuations" placeholder="Scheme or report reference" one="valuation" many="valuations" icon="ri-scales-3-line"
        emptyHeading="Not valued yet" emptyText="A valuation sets aside what the city owes its staff on a date." (chosen)="openValuation($event)" />
    } @else {
      <app-fin-table [register]="schemeList" [columns]="schemeColumns" label="Schemes" placeholder="Name or code" one="scheme" many="schemes" icon="ri-user-heart-line" [clickable]="can('payroll.setup')"
        emptyHeading="No scheme yet" emptyText="Each scheme has its own liability account." (chosen)="scheme($event)" />
    }
    <app-fin-panels [screen]="this" [describe]="describe" />
  `,
})
export class FinStaffLiabilitiesComponent extends FinRegisterScreen implements OnInit {
  private route = inject(ActivatedRoute);
  readonly tabs = [{ id: 'claims', label: 'Claims' }, { id: 'valuations', label: 'Valuations' }, { id: 'schemes', label: 'Schemes' }];
  readonly tab = signal('claims');
  readonly schemes = signal<StaffScheme[] | null>(null);
  readonly active = computed(() => (this.schemes() ?? []).filter((s) => s.isActive));
  readonly claims = this.register('/staff-liabilities/claims', undefined, 10);
  readonly valuations = this.register('/staff-liabilities/valuations', undefined, 10);
  readonly schemeList = this.register<StaffScheme>('/staff-liabilities/schemes', undefined, 10);
  share = promisedShare;
  lower = (basis: string) => (basis === "Actuary's report" ? 'the actuary’s report' : basis === 'Own estimate' ? 'the city’s own estimate' : 'payroll records');

  readonly claimColumns: FinColumn[] = [
    { head: 'Employee', text: (c) => c.name, sub: (c) => `${c.employeeNo} · ${c.claimNo}` },
    { head: 'For', hide: 'md', text: (c) => c.schemeName, sub: (c) => c.reason },
    { head: 'Order', hide: 'lg', text: (c) => c.orderRef },
    { head: 'Amount', num: true, text: (c) => this.money(c.amount) },
    { head: 'Status', tag: (c) => STAGE[c.stage] },
  ];
  readonly valuationColumns: FinColumn[] = [
    { head: 'Scheme', text: (v) => v.schemeName, sub: (v) => `${v.fundCode} · ${v.reference}` },
    { head: 'As on', text: (v) => this.date(v.asOn) },
    { head: 'From', hide: 'lg', text: (v) => v.basisName },
    { head: 'Valued at', num: true, text: (v) => this.money(v.amount) },
    { head: 'Books moved by', num: true, hide: 'md', text: (v) => (v.change ? `${v.change < 0 ? '− ' : '+ '}${this.money(Math.abs(v.change))}` : 'Nothing') },
    { head: 'Status', tag: (v) => (v.voucher ? this.stateTag(v.state) : { tone: 'done', text: 'No change needed' }) },
  ];
  readonly schemeColumns: FinColumn[] = [
    { head: 'Scheme', text: (s) => s.name, sub: (s) => s.code },
    { head: 'Held in', text: (s) => s.liabilityHead.name, sub: (s) => s.liabilityHead.code },
    { head: 'Charged to', hide: 'md', text: (s) => s.expenseHead.name, sub: (s) => s.expenseHead.code },
    { head: 'Status', tag: (s) => (s.isActive ? { tone: 'done', text: 'In use' } : { tone: 'neutral', text: 'Closed' }) },
  ];

  constructor() {
    super();
    effect(() => {
      const tab = this.tab();
      untracked(() => (tab === 'claims' ? this.claims : tab === 'valuations' ? this.valuations : this.schemeList).load());
    });
  }

  ngOnInit(): void {
    const tab = this.route.snapshot.queryParamMap.get('tab');
    if (tab && this.tabs.some((t) => t.id === tab)) this.tab.set(tab);
    this.loadChoices();
    this.loadSchemes();
  }

  private loadSchemes(): void {
    this.fin.get<{ items: StaffScheme[] }>('/staff-liabilities/schemes', { limit: 100 }).subscribe({ next: (p) => this.schemes.set(p.items), error: (e) => this.failed(e) });
  }

  refresh(): void {
    this.loadSchemes();
    (this.tab() === 'claims' ? this.claims : this.tab() === 'valuations' ? this.valuations : this.schemeList).load();
  }

  openValuation(v: any): void {
    if (v.voucher) this.openVoucher(v.voucher.id);
    else this.outcome.set({ tone: 'ok', text: `${v.schemeName} already stood at ${this.money(v.amount)} on ${this.date(v.asOn)}, so no entry was needed.` });
  }

  private places() {
    return [{ key: 'schemeId', label: 'Scheme', type: 'select' as const, options: this.active().map((s) => ({ value: s.id, label: s.name })) },
      { key: 'fundId', label: 'Fund', type: 'select' as const, options: this.funds() }, { key: 'functionId', label: 'Function', type: 'select' as const, options: this.functions() }];
  }

  value(): void {
    const places = () => this.places();
    this.openForm({
      heading: 'Enter a valuation', submit: 'Send for approval', note: 'The books are brought to this figure by an entry that someone else approves.',
      get fields() {
        return [...places(), { key: 'asOn', label: 'As on', type: 'date' as const, max: new Date().toISOString().slice(0, 10) },
          { key: 'amount', label: 'What the city owes its staff on that day (₹)', type: 'number' as const },
          { key: 'basis', label: 'Where the figure comes from', type: 'select' as const, options: [{ value: 'ACTUARY', label: 'Actuary’s report' }, { value: 'PAYROLL', label: 'Payroll records' }, { value: 'ESTIMATE', label: 'The city’s own estimate' }] },
          { key: 'reference', label: 'Report or file number' }];
      },
      values: { asOn: this.today },
      send: (v) => this.post('/staff-liabilities/valuations', v),
      done: (r: any) => (r.voucher ? `The valuation is waiting for approval as voucher ${r.voucher.number}.` : 'The books already stood at that figure, so no entry was needed.'),
    });
  }

  claim(): void {
    const places = () => this.places();
    this.openForm({
      heading: 'Enter a claim', submit: 'Send for approval', note: 'Someone else approves it against what is set aside. It is then paid through Payments.',
      get fields() {
        return [...places(), { key: 'name', label: 'Employee’s name' }, { key: 'employeeNo', label: 'Employee number' },
          { key: 'reason', label: 'What it is for', hint: 'Like “Gratuity on retirement, 31 August”' }, { key: 'orderRef', label: 'Sanction order' },
          { key: 'amount', label: 'Amount (₹)', type: 'number' as const }, { key: 'accountNumber', label: 'Bank account number' }, { key: 'ifsc', label: 'IFSC' }];
      },
      send: (v) => this.post('/staff-liabilities/claims', v), done: (r: any) => `Claim ${r.claimNo} is waiting for approval.`,
    });
  }

  scheme(s: StaffScheme | null): void {
    this.openForm({
      heading: s ? s.name : 'Add a scheme', submit: 'Save',
      fields: [...(s ? [] : [{ key: 'code', label: 'Short code' }]), { key: 'name', label: 'Name' },
        { key: 'liabilityHeadId', label: 'What is owed is held in', type: 'head' as const, query: { headType: 'LIABILITY' } },
        { key: 'expenseHeadId', label: 'Charged to', type: 'head' as const, query: { headType: 'EXPENSE' } },
        ...(s ? [{ key: 'isActive', label: 'In use', type: 'checkbox' as const }] : [])],
      values: s ? { name: s.name, liabilityHeadId: s.liabilityHead, expenseHeadId: s.expenseHead, isActive: s.isActive } : {},
      send: (v) => (s ? this.put(`/staff-liabilities/schemes/${s.id}`, { ...v, code: s.code }) : this.post('/staff-liabilities/schemes', v)),
      done: (r: any) => `${r.name} is saved.`,
    });
  }

  readonly describe = (c: any): FinRecord => ({
    heading: c.claimNo,
    tag: STAGE[c.stage],
    warnings: c.blocker ? [c.blocker] : [],
    rows: [
      { label: 'Amount', value: this.money(c.amount) }, { label: 'Employee', value: `${c.name}, ${c.employeeNo}` }, { label: 'Scheme', value: c.schemeName },
      { label: 'For', value: c.reason }, { label: 'Sanction order', value: c.orderRef }, { label: 'Paid into', value: `${c.account}, ${c.ifsc}` },
      { label: 'Entered by', value: `${this.who(c.requestedBy)}, ${this.date(c.requestedAt)}` },
      ...(c.decidedBy ? [{ label: c.status === 'REFUSED' ? 'Refused by' : 'Approved by', value: `${this.who(c.decidedBy)}, ${this.date(c.decidedAt)}` }] : []),
      ...(c.remark ? [{ label: c.status === 'REFUSED' ? 'Refused because' : 'Remark', value: c.remark }] : []),
      ...(c.payment?.utr ? [{ label: 'Bank reference', value: c.payment.utr }] : []),
      ...(c.payment?.failureReason ? [{ label: 'The bank did not pay it', value: c.payment.failureReason }] : []),
    ],
    note: c.stage === 'APPROVED' ? 'It is waiting in Payments, under Pension and leave.' : '',
    actions: [
      ...(c.can.approve ? [{ label: 'Approve', main: true, run: () => this.post(`/staff-liabilities/claims/${c.id}/approve`) }] : []),
      ...(c.can.refuse ? [{ label: 'Refuse', ask: 'Why it is refused', run: (reason: string) => this.post(`/staff-liabilities/claims/${c.id}/refuse`, { reason }) }] : []),
    ],
  });
}
