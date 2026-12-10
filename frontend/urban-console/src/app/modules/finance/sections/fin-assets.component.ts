import { Component, OnInit, computed, effect, signal, untracked } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjSummaryRow, SummaryListComponent, TagComponent } from '../../../shared/ui';
import { PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinForm } from '../dialogs/form-panel/fin-form-panel.component';
import { FinRecord } from '../dialogs/record-panel/fin-record-panel.component';
import { moneyExact } from '../../../shared/format/pj-format';
import { monthName } from '../fin-utils';
import { FinPanelsComponent } from './fin-register-panels.component';
import { FinRegisterScreen } from './fin-register-screen';
import { FinColumn, FinTableComponent } from './fin-table.component';
import { FinTabsComponent } from './fin-tabs.component';

const KIND: Record<string, string> = { ADDED: 'Brought onto the register', IMPROVED: 'Improved', REVALUED: 'Revalued', DEPRECIATED: 'Depreciation', DISPOSED: 'Disposed of' };

/** Fixed assets (FIN-F16): the register, depreciation runs, asset classes and the check against the books. */
@Component({
  selector: 'app-fin-assets',
  standalone: true,
  imports: [IconComponent, SummaryListComponent, TagComponent, PtxOutcomeComponent, FinTableComponent, FinPanelsComponent, FinTabsComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <div class="fin-switches">
      <app-fin-tabs [tabs]="tabs" [(value)]="tab" label="Part of fixed assets" />
      @if (can('assets.manage') && tab() === 'register') {
        <div class="pj-btn-row">
          <button type="button" class="pj-btn pj-btn-secondary" (click)="addOpening()">Add from opening balances</button>
          <button type="button" class="pj-btn pj-btn-main" (click)="addSpending()"><app-icon name="ri-add-line" [size]="18"></app-icon> Add from spending</button>
        </div>
      }
      @if (can('assets.manage') && tab() === 'depreciation') { <button type="button" class="pj-btn pj-btn-main" (click)="depreciate()">Run depreciation</button> }
      @if (can('assets.setup') && tab() === 'classes') {
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="accounts()">Accounts used</button><button type="button" class="pj-btn pj-btn-main" (click)="editClass(null)"><app-icon name="ri-add-line" [size]="18"></app-icon> Add a class</button></div>
      }
    </div>
    @if (tab() === 'register') {
      <app-fin-table [register]="list" [columns]="columns" label="Assets" placeholder="Number, name, place or reference" one="asset" many="assets" icon="ri-building-2-line"
        emptyHeading="No assets on the register" emptyText="Add what is in the opening balances, then new spending as it arrives." (chosen)="openRecord('/assets/' + $event.id)" />
    } @else if (tab() === 'depreciation') {
      <app-fin-table [register]="runs" [columns]="runColumns" label="Depreciation runs" placeholder="Month, as 2026-10" one="run" many="runs" icon="ri-history-line"
        emptyHeading="Depreciation has not been run" emptyText="Run it for a month that has ended." (chosen)="openVoucher($event.vouchers[0].id)" />
    } @else if (tab() === 'classes') {
      <app-fin-table [register]="classes" [columns]="classColumns" label="Asset classes" placeholder="Code or name" one="class" many="classes" icon="ri-folder-line"
        emptyHeading="No asset classes" [clickable]="can('assets.setup')" (chosen)="editClass($event)" />
    } @else {
      <section class="ptx-home-panel fin-pad" aria-label="Register against the books">
        @if (control(); as c) {
          <p><pj-tag [tone]="c.agrees ? 'done' : 'problem'">{{ c.agrees ? 'The register agrees with the books' : 'The register and the books differ' }}</pj-tag>
            <span class="fin-note">A difference is spending or an opening balance not yet put on the register.</span></p>
          <pj-summary-list [rows]="controlRows()" />
        }
      </section>
    }
    <app-fin-panels [screen]="this" [describe]="describe" />
  `,
})
export class FinAssetsComponent extends FinRegisterScreen implements OnInit {
  readonly tabs = [{ id: 'register', label: 'Register' }, { id: 'depreciation', label: 'Depreciation' }, { id: 'classes', label: 'Classes' }, { id: 'control', label: 'Against the books' }];
  readonly tab = signal('register');
  readonly control = signal<any>(null);
  readonly classList = signal<any[]>([]);
  readonly classOptions = computed(() => this.classList().filter((c) => c.isActive).map((c) => ({ value: c.id, label: c.name })));
  readonly controlRows = computed<PjSummaryRow[]>(() => (this.control()?.rows || []).map((r: any) => ({ label: `${r.code} ${r.name}`, value: `Books ${moneyExact(r.books)} · register ${moneyExact(r.register)}${r.difference ? ' · differs by ' + moneyExact(r.difference) : ''}` })));
  readonly list = this.register('/assets');
  readonly runs = this.register('/depreciation');
  readonly classes = this.register('/asset-classes', () => ({}), 50);

  readonly columns: FinColumn[] = [
    { head: 'Asset', text: (a) => a.name, sub: (a) => `${a.assetNo} · ${a.className}${a.location ? ' · ' + a.location : ''}` },
    { head: 'Cost', num: true, hide: 'md', text: (a) => this.money(a.cost) },
    { head: 'Depreciation', num: true, hide: 'lg', text: (a) => this.money(a.depreciation) },
    { head: 'Value', num: true, text: (a) => this.money(a.value) },
    { head: 'Status', tag: (a) => (a.status === 'DISPOSED' ? { tone: 'neutral', text: 'Disposed of' } : a.status === 'WAITING' || a.waiting ? { tone: 'pending', text: 'Waiting for approval' } : a.status === 'REMOVED' ? { tone: 'neutral', text: 'Taken off' } : { tone: 'done', text: 'In use' }) },
  ];
  readonly runColumns: FinColumn[] = [
    { head: 'Up to', text: (r) => monthName(r.month), sub: (r) => r.vouchers.map((v: any) => v.number).join(', ') },
    { head: 'Assets', num: true, text: (r) => String(r.assets) },
    { head: 'Depreciation', num: true, text: (r) => this.money(r.amount) },
    { head: 'Status', tag: (r) => this.stateTag(r.waiting ? 'waiting' : 'posted') },
  ];
  readonly classColumns: FinColumn[] = [
    { head: 'Class', text: (c) => c.name, sub: (c) => c.code },
    { head: 'Asset account', hide: 'md', text: (c) => `${c.assetHead.code} ${c.assetHead.name}` },
    { head: 'Life', num: true, text: (c) => (c.lifeYears ? `${c.lifeYears} years` : 'Not depreciated') },
    { head: 'Kept at the end', num: true, hide: 'lg', text: (c) => `${c.salvagePercent}%` },
  ];

  constructor() {
    super();
    effect(() => {
      const tab = this.tab();
      untracked(() => {
        if (tab === 'depreciation') this.runs.load();
        if (tab === 'classes') this.classes.load();
        if (tab === 'control') this.fin.get('/assets-control').subscribe({ next: (c) => this.control.set(c), error: (e) => this.failed(e) });
      });
    });
  }

  ngOnInit(): void {
    this.loadChoices();
    this.list.load();
    this.loadClasses();
  }

  private loadClasses(): void {
    this.fin.get<any>('/asset-classes', { limit: 100 }).subscribe({ next: (p) => this.classList.set(p.items) });
  }

  refresh(): void {
    this.loadClasses();
    const tab = this.tab();
    if (tab === 'register') this.list.load();
    if (tab === 'depreciation') this.runs.load();
    if (tab === 'classes') this.classes.load();
  }

  private common() {
    return [
      { key: 'name', label: 'Name of the asset' }, { key: 'classId', label: 'Class', type: 'select' as const, options: this.classOptions() },
      { key: 'fundId', label: 'Fund', type: 'select' as const, options: this.funds() }, { key: 'functionId', label: 'Function', type: 'select' as const, options: this.functions() },
      { key: 'location', label: 'Place', optional: true }, { key: 'externalRef', label: 'Municipal property or map reference', optional: true },
      { key: 'acquiredOn', label: 'Acquired on', type: 'date' as const, max: this.today }, { key: 'inUseFrom', label: 'In use from', type: 'date' as const },
    ];
  }

  addOpening(): void {
    const fields = () => [...this.common(), { key: 'cost', label: 'Cost (₹)', type: 'number' as const }, { key: 'accumulated', label: 'Depreciation so far (₹)', type: 'number' as const }];
    const form: FinForm = {
      heading: 'Add an asset already in the books', submit: 'Add', note: 'For assets in the opening balances. No voucher is made.', get fields() { return fields(); }, values: { accumulated: 0 },
      send: (v) => this.post('/assets', { ...v, source: 'OPENING' }), done: (a: any) => `${a.assetNo} is on the register.`,
    };
    this.openForm(form);
  }

  /** Details first, then the spending that makes up its cost. */
  addSpending(): void {
    let details: any = null;
    const fields = () => this.common();
    this.openForm({
      heading: 'Add an asset from spending', submit: 'Choose the spending', note: 'Spending on the class’s account is recorded as it is; work in progress is moved across by a voucher.',
      get fields() { return fields(); },
      send: (v) => { details = v; return this.fin.get('/asset-spending', { classId: v['classId'], limit: 1 }); },
      done: () => { setTimeout(() => this.chooseSpending('Add the asset', details.classId, (ids) => this.post('/assets', { ...details, source: 'SPENDING', voucherLineIds: ids }), 'The asset was added.')); return 'Now choose the spending.'; },
    });
  }

  private chooseSpending(submit: string, classId: string, send: (ids: string[], text: string) => any, done: string, ask?: string): void {
    this.openPick({
      heading: 'Spending not on the register', submit, path: '/asset-spending', query: { classId }, ask, placeholder: 'Voucher or words', empty: 'No unregistered spending for this class',
      title: (x) => x.narration, sub: (x) => `${this.date(x.date)} · ${x.voucherNo} · ${x.accountName}`, amount: (x) => x.amount, send, done,
    });
  }

  depreciate(): void {
    this.openForm({
      heading: 'Run depreciation', submit: 'Work it out and send for approval', note: 'Straight line, month by month, from where the last run stopped up to the month chosen.',
      fields: [{ key: 'month', label: 'Up to the month', type: 'month' }],
      send: (v) => this.post('/depreciation', v), done: (r: any) => `Depreciation up to ${monthName(r.month)} was sent for approval (${r.numbers.join(', ')}).`,
    });
  }

  editClass(c: any): void {
    this.openForm({
      heading: c ? `Change ${c.name}` : 'Add an asset class', submit: 'Save',
      fields: [
        { key: 'code', label: 'Short code' }, { key: 'name', label: 'Name' },
        { key: 'assetHeadId', label: 'Asset account', type: 'head', query: { headType: 'ASSET' } },
        { key: 'accumulatedHeadId', label: 'Accumulated depreciation account', type: 'head', query: { headType: 'ASSET' } },
        { key: 'expenseHeadId', label: 'Depreciation expense account', type: 'head', query: { headType: 'EXPENSE' } },
        { key: 'lifeYears', label: 'Useful life in years', type: 'number', hint: '0 if it is not depreciated' },
        { key: 'salvagePercent', label: 'Kept at the end (%)', type: 'number' }, { key: 'isActive', label: 'In use', type: 'checkbox' },
      ],
      values: c ? { ...c, assetHeadId: c.assetHead, accumulatedHeadId: c.accumulatedHead, expenseHeadId: c.expenseHead } : { lifeYears: 0, salvagePercent: 0, isActive: true },
      send: (v) => (c ? this.put(`/asset-classes/${c.id}`, v) : this.post('/asset-classes', v)), done: () => 'The class is saved.',
    });
  }

  accounts(): void {
    this.fin.get<any>('/assets/setup').subscribe({
      next: (s) => this.openForm({
        heading: 'Accounts the register uses', submit: 'Save',
        fields: [
          { key: 'cwipHeadId', label: 'Capital work-in-progress', type: 'head', query: { headType: 'ASSET' } },
          { key: 'reserveHeadId', label: 'Revaluation reserve', type: 'head', query: { headType: 'LIABILITY' } },
          { key: 'gainHeadId', label: 'Profit on disposal', type: 'head', query: { headType: 'INCOME' } },
          { key: 'lossHeadId', label: 'Loss on disposal or revaluation', type: 'head', query: { headType: 'EXPENSE' } },
        ],
        values: { cwipHeadId: s.cwipHead, reserveHeadId: s.reserveHead, gainHeadId: s.gainHead, lossHeadId: s.lossHead },
        send: (v) => this.put('/assets/setup', v), done: () => 'The accounts are saved.',
      }),
      error: (e) => this.failed(e),
    });
  }

  readonly describe = (a: any): FinRecord => ({
    heading: a.assetNo,
    tag: a.status === 'DISPOSED' ? { tone: 'neutral', text: 'Disposed of' } : a.waiting ? { tone: 'pending', text: 'Waiting for approval' } : { tone: 'done', text: 'In use' },
    rows: [
      { label: 'Asset', value: a.name }, { label: 'Value', value: this.money(a.value) }, { label: 'Cost', value: this.money(a.cost) },
      { label: 'Depreciation', value: this.money(a.depreciation) + (a.depreciatedTo ? ` up to ${monthName(a.depreciatedTo)}` : '') },
      { label: 'Class', value: `${a.className}${a.lifeYears ? ', ' + a.lifeYears + ' years' : ''}` }, { label: 'Fund and function', value: `${a.fundCode} · ${a.functionName}` },
      { label: 'Place', value: a.location || '' }, { label: 'Property or map reference', value: a.externalRef || '' }, { label: 'In use from', value: this.date(a.inUseFrom) },
    ],
    lists: [{ title: 'History', items: a.events.map((e: any) => ({
      title: KIND[e.kind], sub: `${this.date(e.date)}${e.remark ? ' · ' + e.remark : ''}`,
      amount: this.money(e.kind === 'DEPRECIATED' ? e.depreciation : e.cost), tag: e.voucher ? this.stateTag(e.state) : null, voucher: e.voucher,
    })) }],
    actions: [
      ...(a.can.improve ? [{ label: 'Add improvement', open: () => this.chooseSpending('Add to the asset', a.classId, (ids, remark) => this.post(`/assets/${a.id}/improve`, { voucherLineIds: ids, remark }), 'The improvement was added.', 'What was improved') }] : []),
      ...(a.can.revalue ? [{ label: 'Revalue', open: () => this.openForm({
        heading: 'Revalue the asset', submit: 'Send for approval', note: `It stands at ${this.money(a.value)}.`,
        fields: [{ key: 'newValue', label: 'New value (₹)', type: 'number' }, { key: 'reason', label: 'Basis of the valuation' }],
        send: (v) => this.post(`/assets/${a.id}/revalue`, v), done: () => 'The revaluation was sent for approval.',
      }) }] : []),
      ...(a.can.dispose ? [{ label: 'Dispose of', open: () => this.openForm({
        heading: 'Dispose of the asset', submit: 'Send for approval', note: `It stands at ${this.money(a.value)}.`,
        fields: [
          { key: 'disposalDate', label: 'Date', type: 'date', max: this.today }, { key: 'proceeds', label: 'Sale proceeds (₹)', type: 'number', hint: '0 if scrapped' },
          { key: 'moneyHeadId', label: 'Received into', type: 'head', query: { cashOnly: true }, show: (v) => Number(v['proceeds']) > 0 }, { key: 'reason', label: 'How and why' },
        ],
        values: { disposalDate: this.today, proceeds: 0 },
        send: (v) => this.post(`/assets/${a.id}/dispose`, v), done: () => 'The disposal was sent for approval.',
      }) }] : []),
    ],
  });
}
