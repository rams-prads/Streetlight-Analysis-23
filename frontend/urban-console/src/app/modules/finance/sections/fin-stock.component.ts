import { Component, OnInit, computed, effect, signal, untracked } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjSummaryRow, SummaryListComponent, TagComponent } from '../../../shared/ui';
import { PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinRecord } from '../dialogs/record-panel/fin-record-panel.component';
import { moneyExact } from '../../../shared/format/pj-format';
import { FinPanelsComponent } from './fin-register-panels.component';
import { FinRegisterScreen } from './fin-register-screen';
import { FinColumn, FinTableComponent } from './fin-table.component';
import { FinTabsComponent } from './fin-tabs.component';

const MOVE: Record<string, string> = { RECEIPT: 'Received', ISSUE: 'Issued', COUNT: 'Counted' };
const quantity = (n: number) => n.toLocaleString('en-IN', { maximumFractionDigits: 3 });

/** Stores value (FIN-F18): items at weighted average, movements from Stores, issues taken to the books and the check against them. */
@Component({
  selector: 'app-fin-stock',
  standalone: true,
  imports: [IconComponent, SummaryListComponent, TagComponent, PtxOutcomeComponent, FinTableComponent, FinPanelsComponent, FinTabsComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <div class="fin-switches">
      <app-fin-tabs [tabs]="tabs" [(value)]="tab" label="Part of stores value" />
      @if (can('stock.manage')) {
        <div class="pj-btn-row">
          <button type="button" class="pj-btn pj-btn-tertiary" (click)="charging()">Fund and function</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="addItem()">Add an item</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="post_()">Take issues to the books</button>
          <button type="button" class="pj-btn pj-btn-main" (click)="load()"><app-icon name="ri-upload-2-line" [size]="18"></app-icon> Load movements</button>
        </div>
      }
    </div>
    @if (tab() === 'items') {
      <app-fin-table [register]="list" [columns]="columns" label="Stock items" placeholder="Code or name" one="item" many="items" icon="ri-archive-line"
        emptyHeading="No stock items" emptyText="Add an item, then load what Stores received and issued." (chosen)="openRecord('/stock/items/' + $event.id)" />
    } @else {
      <section class="ptx-home-panel fin-pad" aria-label="Valuation against the books">
        @if (control(); as c) {
          <p><pj-tag [tone]="c.agrees ? 'done' : 'problem'">{{ c.agrees ? 'The valuation agrees with the books' : 'The valuation and the books differ' }}</pj-tag>
            <span class="fin-note">Receipts reach the books through the supplier’s bill, charged to the stock account.</span></p>
          <pj-summary-list [rows]="controlRows()" />
        }
      </section>
    }
    <app-fin-panels [screen]="this" [describe]="describe" />
  `,
})
export class FinStockComponent extends FinRegisterScreen implements OnInit {
  readonly tabs = [{ id: 'items', label: 'Items' }, { id: 'control', label: 'Against the books' }];
  readonly tab = signal('items');
  readonly control = signal<any>(null);
  readonly controlRows = computed<PjSummaryRow[]>(() => (this.control()?.rows || []).map((r: any) => ({
    label: `${r.code} ${r.name}`,
    value: `Books ${moneyExact(r.books)} · valuation ${moneyExact(r.valuation)}${r.unposted ? ' · issues not yet posted ' + moneyExact(r.unposted) : ''}${r.notBilled ? ' · received, no bill passed yet ' + moneyExact(r.notBilled) : ''}${r.difference ? ' · differs by ' + moneyExact(r.difference) : ''}`,
  })));
  readonly list = this.register('/stock/items');
  readonly columns: FinColumn[] = [
    { head: 'Item', text: (i) => i.name, sub: (i) => `${i.code} · ${i.stockAccount}` },
    { head: 'In stock', num: true, text: (i) => `${quantity(i.quantity)} ${i.unit}` },
    { head: 'Average cost', num: true, hide: 'lg', text: (i) => this.money(i.average) },
    { head: 'Value', num: true, text: (i) => this.money(i.value) },
    { head: 'Last movement', hide: 'md', text: (i) => (i.lastMove ? this.date(i.lastMove) : '—') },
    { head: 'Books', tag: (i) => (i.unposted ? { tone: 'pending', text: `${this.money(i.unposted)} to post` } : { tone: 'done', text: 'Up to date' }) },
  ];

  constructor() {
    super();
    effect(() => {
      const tab = this.tab();
      untracked(() => {
        if (tab === 'control') this.loadControl();
      });
    });
  }

  ngOnInit(): void {
    this.loadChoices();
    this.list.load();
  }

  refresh(): void {
    this.list.load();
    if (this.tab() === 'control') this.loadControl();
  }

  private loadControl(): void {
    this.fin.get('/stock/control').subscribe({ next: (c) => this.control.set(c), error: (e) => this.failed(e) });
  }

  addItem(): void {
    this.openForm({
      heading: 'Add a stock item', submit: 'Add',
      fields: [
        { key: 'code', label: 'Short code' }, { key: 'name', label: 'Name' }, { key: 'unit', label: 'Counted in', hint: 'For example bag, metre, kg' },
        { key: 'stockHeadId', label: 'Stock account', type: 'head', query: { headType: 'ASSET' } },
        { key: 'expenseHeadId', label: 'Issues are charged to', type: 'head', query: { headType: 'EXPENSE' } },
      ],
      send: (v) => this.post('/stock/items', v), done: () => 'The item is added.',
    });
  }

  load(): void {
    this.openForm({
      heading: 'Load stock movements', submit: 'Check and load',
      note: 'First line of the file: date,item,type,quantity,value,reference,function. Types: RECEIPT (with its cost), ISSUE (with the function code) and COUNT (the counted quantity). Stores (Module 17) is not connected yet.',
      fields: [{ key: 'csv', label: 'Movements file (CSV)', type: 'csv' }],
      send: (v) => this.post('/stock/moves', v), done: (r: any) => `${r.recorded} ${r.recorded === 1 ? 'movement' : 'movements'} recorded.`,
    });
  }

  post_(): void {
    this.openForm({
      heading: 'Take issues to the books', submit: 'Send for approval', note: 'One journal for the issues and count differences up to the date.',
      fields: [{ key: 'on', label: 'Up to', type: 'date', max: this.today }], values: { on: this.today },
      send: (v) => this.post('/stock/post', v), done: (r: any) => `Voucher ${r.number} was sent for approval.`,
    });
  }

  charging(): void {
    this.fin.get<any>('/stock/setup').subscribe({
      next: (s) => this.openForm({
        heading: 'Fund and function for stores', submit: 'Save',
        fields: [{ key: 'fundId', label: 'Fund', type: 'select', options: this.funds() }, { key: 'functionId', label: 'Function when a movement names none', type: 'select', options: this.functions() }],
        values: s, send: (v) => this.put('/stock/setup', v), done: () => 'Saved.',
      }),
      error: (e) => this.failed(e),
    });
  }

  readonly describe = (i: any): FinRecord => ({
    heading: i.code,
    tag: i.unposted ? { tone: 'pending', text: 'Issues to post' } : { tone: 'done', text: 'Up to date' },
    rows: [
      { label: 'Item', value: i.name }, { label: 'Value', value: this.money(i.value) }, { label: 'In stock', value: `${quantity(i.quantity)} ${i.unit}` },
      { label: 'Average cost', value: this.money(i.average) }, { label: 'Stock account', value: i.stockAccount },
    ],
    lists: [{
      title: i.movements > i.moves.length ? `Latest ${i.moves.length} of ${i.movements} movements` : 'Movements', empty: 'Nothing has moved yet.',
      items: i.moves.map((m: any) => ({
        title: `${MOVE[m.kind]} ${quantity(Math.abs(m.quantity))} ${i.unit}${m.kind === 'COUNT' ? (m.quantity < 0 ? ' short' : ' over') : ''}`,
        sub: `${this.date(m.date)} · ${m.reference}`, amount: this.money(m.value), voucher: m.voucher,
        tag: m.unposted ? { tone: 'pending' as const, text: 'Not in the books' } : null,
      })),
    }],
  });
}
