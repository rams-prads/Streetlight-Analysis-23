import { Component, OnInit, computed, effect, signal, untracked } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { plural } from '../../../shared/format/pj-format';
import { PjTone } from '../../../shared/ui';
import { PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinRecord } from '../dialogs/record-panel/fin-record-panel.component';
import { saveBlob } from '../fin-utils';
import { FinPanelsComponent } from './fin-register-panels.component';
import { FinRegisterScreen } from './fin-register-screen';
import { FinColumn, FinTableComponent } from './fin-table.component';
import { FinTabsComponent } from './fin-tabs.component';

const STATUS: Record<string, { tone: PjTone; text: string }> = {
  OPEN: { tone: 'pending', text: 'Waiting for a reply' }, REPLIED: { tone: 'info', text: 'With audit' },
  CLOSED: { tone: 'done', text: 'Closed' }, DROPPED: { tone: 'neutral', text: 'Dropped' },
};
const KIND: Record<string, string> = { REPLY: 'Reply', REMARK: 'Audit remark', CLOSED: 'Closed', DROPPED: 'Dropped', REOPENED: 'Reopened' };
const CHECK: Record<string, { tone: PjTone; text: string }> = {
  PENDING: { tone: 'pending', text: 'To check' }, IN_ORDER: { tone: 'done', text: 'In order' }, QUERY: { tone: 'problem', text: 'Queried' },
};

/** Audit (FIN-F26): internal queries and statutory objections tied to vouchers, and the vouchers drawn for internal audit. */
@Component({
  selector: 'app-fin-audit',
  standalone: true,
  imports: [IconComponent, PtxOutcomeComponent, FinTableComponent, FinPanelsComponent, FinTabsComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <div class="fin-switches">
      @if (can('audit.viewAll')) { <app-fin-tabs [tabs]="tabs" [(value)]="tab" label="Part of audit" /> } @else { <span></span> }
      <div class="pj-btn-row">
        @if (tab() === 'paras') {
          <button type="button" class="pj-btn pj-btn-secondary" (click)="download()">Download</button>
          @if (can('audit.record')) { <button type="button" class="pj-btn pj-btn-main" (click)="raise()"><app-icon name="ri-add-line" [size]="18"></app-icon> {{ can('audit.sample') ? 'Raise a query' : 'Record an objection' }}</button> }
        } @else if (can('audit.sample')) {
          <button type="button" class="pj-btn pj-btn-main" (click)="draw()"><app-icon name="ri-search-eye-line" [size]="18"></app-icon> Draw a sample</button>
        }
      </div>
    </div>
    @if (tab() === 'paras') {
      @if (summaryText(); as s) { <p class="fin-note">{{ s }}</p> }
      <app-fin-table [register]="paras" [columns]="paraColumns" label="Audit queries and objections" placeholder="Number, heading, para or person" one="query" many="queries" icon="ri-file-search-line"
        emptyHeading="No audit queries" (chosen)="show('paras', $event)" />
    } @else {
      <app-fin-table [register]="samples" [columns]="sampleColumns" label="Audit samples" placeholder="Sample number" one="sample" many="samples" icon="ri-search-eye-line"
        emptyHeading="No samples drawn" emptyText="Draw vouchers of a period to check them." (chosen)="show('samples', $event)" />
    }
    <app-fin-panels [screen]="this" [describe]="describe" />
  `,
})
export class FinAuditComponent extends FinRegisterScreen implements OnInit {
  readonly tabs = [{ id: 'paras', label: 'Queries and objections' }, { id: 'samples', label: 'Samples' }];
  readonly tab = signal('paras');
  readonly summary = signal<any>(null);
  readonly summaryText = computed(() => {
    const s = this.summary();
    if (!s) return '';
    return `${plural(s.open, 'query', 'queries')} waiting for a reply, ${s.replied} with audit, ${s.overdue} past the date. ${this.money(s.amount)} is under question.`;
  });
  readonly paras = this.register('/audit/paras');
  readonly samples = this.register('/audit/samples');

  readonly paraColumns: FinColumn[] = [
    { head: 'Query', text: (p) => p.title, sub: (p) => `${p.number} · ${p.sourceName}${p.reference ? ' · ' + p.reference : ''} · ${p.auditYear}` },
    { head: 'With', hide: 'lg', text: (p) => (p.assignedTo ? this.who(p.assignedTo) : '—') },
    { head: 'Reply by', hide: 'md', text: (p) => (p.replyDue ? this.date(p.replyDue) : '—') },
    { head: 'Amount', num: true, text: (p) => this.money(p.amount) },
    { head: 'Status', tag: (p) => (p.overdue ? { tone: 'problem', text: 'Reply overdue' } : STATUS[p.status]) },
  ];
  readonly sampleColumns: FinColumn[] = [
    { head: 'Sample', text: (s) => s.number, sub: (s) => `${this.date(s.from)} to ${this.date(s.to)}` },
    { head: 'Drawn from', num: true, hide: 'md', text: (s) => `${s.population} · ${this.money(s.populationValue)}` },
    { head: 'Vouchers', num: true, text: (s) => String(s.size) },
    { head: 'Checked', num: true, text: (s) => String(s.checked) },
    { head: 'Status', tag: (s) => (s.checked < s.size ? { tone: 'pending', text: 'Being checked' } : s.queries ? { tone: 'problem', text: plural(s.queries, 'query', 'queries') } : { tone: 'done', text: 'In order' }) },
  ];

  private kind = 'paras';

  constructor() {
    super();
    effect(() => {
      const tab = this.tab();
      untracked(() => (tab === 'paras' ? this.paras.load() : this.samples.load()));
    });
  }

  ngOnInit(): void {
    this.loadSummary();
  }

  private loadSummary(): void {
    this.fin.get('/audit/summary').subscribe({ next: (s) => this.summary.set(s), error: (e) => this.failed(e) });
  }

  refresh(): void {
    this.loadSummary();
    if (this.tab() === 'paras') this.paras.load();
    else this.samples.load();
  }

  show(kind: string, row: any): void {
    this.kind = kind;
    this.openRecord(`/audit/${kind}/${row.id}`);
  }

  download(): void {
    this.fin.download('/audit/paras/export').subscribe({ next: (b) => saveBlob(b, 'audit-queries.csv'), error: (e) => this.failed(e) });
  }

  raise(): void {
    const year = new Date().getMonth() >= 3 ? new Date().getFullYear() : new Date().getFullYear() - 1;
    const code = (y: number) => `${y}-${String((y + 1) % 100).padStart(2, '0')}`;
    const sources = [
      ...(this.can('audit.sample') ? [{ value: 'INTERNAL', label: 'Internal audit' }] : []),
      { value: 'STATUTORY', label: 'Statutory audit' }, { value: 'CAG', label: 'Comptroller and Auditor General' },
    ];
    this.openForm({
      heading: this.can('audit.sample') ? 'Raise a query' : 'Record an objection', submit: 'Record',
      fields: [
        { key: 'source', label: 'Audit', type: 'select', options: sources },
        { key: 'auditYear', label: 'Year audited', type: 'select', options: [0, 1, 2, 3].map((n) => ({ value: code(year - n), label: code(year - n) })) },
        { key: 'reference', label: 'Para number in the report', optional: true, show: (v) => v['source'] !== 'INTERNAL' },
        { key: 'title', label: 'Heading' }, { key: 'details', label: 'What was found', type: 'textarea' },
        { key: 'category', label: 'Kind', type: 'select', options: [{ value: 'PAYMENT', label: 'Payment' }, { value: 'RECEIPT', label: 'Receipt or demand' }, { value: 'PROCEDURE', label: 'Procedure' }, { value: 'RECORDS', label: 'Records' }, { value: 'LOSS', label: 'Loss or excess' }] },
        { key: 'amount', label: 'Amount under question (₹)', type: 'number' },
        { key: 'raisedOn', label: 'Raised on', type: 'date', max: this.today }, { key: 'replyDue', label: 'Reply by', type: 'date', optional: true },
        { key: 'assignedTo', label: 'Who answers (sign-in name)', optional: true }, { key: 'voucherNumbers', label: 'Voucher numbers, separated by commas', optional: true },
      ],
      values: { raisedOn: this.today, amount: 0, source: sources[0].value },
      send: (v) => this.post('/audit/paras', v), done: (p: any) => `${p.number} is recorded.`,
    });
  }

  draw(): void {
    this.openForm({
      heading: 'Draw a sample', submit: 'Draw', note: 'Every posted voucher at or above the amount, and a random draw from the rest.',
      fields: [
        { key: 'from', label: 'From', type: 'date', max: this.today }, { key: 'to', label: 'To', type: 'date', max: this.today },
        { key: 'above', label: 'Take every voucher from (₹)', type: 'number', hint: '0 to take none by amount' }, { key: 'randomCount', label: 'Number to draw from the rest', type: 'number' },
      ],
      values: { to: this.today, above: 500000, randomCount: 10 },
      send: (v) => this.post('/audit/samples', v), done: (s: any) => `${s.number} holds ${s.size} vouchers.`,
    });
  }

  readonly describe = (x: any): FinRecord => (this.kind === 'paras' ? this.para(x) : this.sample(x));

  private para(p: any): FinRecord {
    return {
      heading: p.number, tag: p.overdue ? { tone: 'problem', text: 'Reply overdue' } : STATUS[p.status],
      rows: [
        { label: 'Query', value: p.title }, { label: 'Found', value: p.details }, { label: 'Audit', value: `${p.sourceName}, ${p.auditYear}${p.reference ? ', ' + p.reference : ''}` },
        { label: 'Kind', value: p.categoryName }, { label: 'Amount', value: this.money(p.amount) }, ...(p.recovered ? [{ label: 'Recovered', value: this.money(p.recovered) }] : []),
        { label: 'Raised', value: `${this.date(p.raisedOn)} by ${this.who(p.raisedBy)}` }, ...(p.replyDue ? [{ label: 'Reply by', value: this.date(p.replyDue) }] : []),
        ...(p.assignedTo ? [{ label: 'With', value: this.who(p.assignedTo) }] : []), ...(p.closureRef ? [{ label: 'Closed on', value: p.closureRef }] : []),
      ],
      lists: [
        { title: 'Vouchers', empty: 'No voucher is linked.', items: p.vouchers.map((v: any) => ({ title: v.narration, sub: this.date(v.date), amount: this.money(v.amount), voucher: v })) },
        { title: 'Replies and decisions', empty: 'No reply yet.', items: p.history.map((h: any) => ({ title: h.text, sub: `${KIND[h.kind]} · ${this.who(h.by)} · ${this.date(h.at)}` })) },
      ],
      actions: [
        ...(p.can.close ? [{ label: 'Close the query', main: true, open: () => this.close(p) }] : []),
        ...(p.can.reply ? [{ label: 'Reply', main: !p.can.close, ask: 'Reply', run: (text: string) => this.post(`/audit/paras/${p.id}/replies`, { text }) }] : []),
        ...(p.can.remark && !p.can.reply ? [{ label: p.status === 'REPLIED' ? 'Send back with a remark' : 'Add a remark', ask: 'Remark', run: (text: string) => this.post(`/audit/paras/${p.id}/replies`, { text }) }] : []),
        ...(p.can.link ? [{ label: 'Link vouchers', ask: 'Voucher numbers, separated by commas', run: (voucherNumbers: string) => this.post(`/audit/paras/${p.id}/vouchers`, { voucherNumbers }) }] : []),
        ...(p.can.reopen ? [{ label: 'Reopen', ask: 'Why it is reopened', run: (reason: string) => this.post(`/audit/paras/${p.id}/reopen`, { reason }) }] : []),
      ],
    };
  }

  private close(p: any): void {
    this.openForm({
      heading: `Close ${p.number}`, submit: 'Close the query', note: p.title,
      fields: [
        { key: 'text', label: 'Decision', type: 'textarea' }, { key: 'recovered', label: 'Amount recovered (₹)', type: 'number' },
        { key: 'reference', label: 'Audit’s letter or minute', optional: p.source === 'INTERNAL' }, { key: 'dropped', label: 'Dropped: the query was not upheld', type: 'checkbox' },
      ],
      values: { recovered: 0 },
      send: (v) => this.post(`/audit/paras/${p.id}/close`, v), done: () => `${p.number} is closed.`,
    });
  }

  private sample(s: any): FinRecord {
    return {
      heading: s.number, tag: s.checked < s.size ? { tone: 'pending', text: 'Being checked' } : { tone: 'done', text: 'Checked' },
      rows: [
        { label: 'Period', value: `${this.date(s.from)} to ${this.date(s.to)}` }, { label: 'Drawn from', value: `${s.population} vouchers, ${this.money(s.populationValue)}` },
        { label: 'Checked', value: `${s.checked} of ${s.size}, ${plural(s.queries, 'query', 'queries')}` }, { label: 'Drawn by', value: this.who(s.createdBy) },
      ],
      lists: [{ title: 'Vouchers', items: s.items.map((i: any) => ({
        title: i.narration, sub: `${this.date(i.date)} · ${i.why === 'VALUE' ? 'by amount' : 'at random'} · ${i.preparedBy.startsWith('system') ? 'posted from a module' : 'prepared by ' + this.who(i.preparedBy)}${i.para ? ' · ' + i.para : ''}`,
        amount: this.money(i.amount), tag: CHECK[i.status], voucher: i.voucher,
        actions: s.can.check && i.status === 'PENDING' ? [
          { label: 'In order', run: () => this.post(`/audit/sample-items/${i.id}`, { inOrder: true }) },
          { label: 'Raise a query', open: () => this.openForm({
            heading: 'Query this voucher', submit: 'Raise the query', note: i.narration,
            fields: [{ key: 'title', label: 'Heading' }, { key: 'remark', label: 'What is wrong', type: 'textarea' }],
            send: (v) => this.post(`/audit/sample-items/${i.id}`, { inOrder: false, ...v }), done: () => 'The query is raised and sent to the preparer.',
          }) },
        ] : [],
      })) }],
    };
  }
}
