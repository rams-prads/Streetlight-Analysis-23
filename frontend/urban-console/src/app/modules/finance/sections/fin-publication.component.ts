import { Component, OnInit, computed, effect, signal, untracked } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjSummaryRow, PjTone, SummaryListComponent, TagComponent } from '../../../shared/ui';
import { PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinRecord } from '../dialogs/record-panel/fin-record-panel.component';
import { signed } from '../fin-utils';
import { FinPanelsComponent } from './fin-register-panels.component';
import { FinRegisterScreen } from './fin-register-screen';
import { FinColumn, FinTableComponent } from './fin-table.component';
import { FinTabsComponent } from './fin-tabs.component';

const STATUS: Record<string, { tone: PjTone; text: string }> = {
  PREPARED: { tone: 'pending', text: 'Waiting to be published' }, PUBLISHED: { tone: 'done', text: 'Published' }, WITHDRAWN: { tone: 'neutral', text: 'Withdrawn' },
};
const MET: Record<string, { tone: PjTone; text: string }> = {
  MET: { tone: 'done', text: 'Met' }, NOT_MET: { tone: 'problem', text: 'Not met' }, UNKNOWN: { tone: 'pending', text: 'Not yet known' },
};

function yearCode(start: number): string {
  return `${start}-${String((start + 1) % 100).padStart(2, '0')}`;
}

const thisYear = () => (new Date().getMonth() >= 3 ? new Date().getFullYear() : new Date().getFullYear() - 1);

/** Publication of accounts and Finance Commission conditions (FIN-F27). */
@Component({
  selector: 'app-fin-publication',
  standalone: true,
  imports: [IconComponent, SummaryListComponent, TagComponent, PtxOutcomeComponent, FinTableComponent, FinPanelsComponent, FinTabsComponent],
  template: `
    <app-ptx-outcome [outcome]="outcome()" (dismiss)="outcome.set(null)" />
    <div class="fin-switches">
      <app-fin-tabs [tabs]="tabs" [(value)]="tab" label="Part of publication" />
      <div class="pj-btn-row">
        @if (tab() === 'accounts') {
          <a class="pj-btn pj-btn-tertiary" [href]="publicPage()" target="_blank" rel="noopener">Public page</a>
          @if (can('publication.prepare')) {
            <button type="button" class="pj-btn pj-btn-secondary" (click)="elsewhere()">Record an earlier year</button>
            <button type="button" class="pj-btn pj-btn-main" (click)="prepare()"><app-icon name="ri-add-line" [size]="18"></app-icon> Prepare accounts</button>
          }
        } @else {
          <label class="fin-month">Grant year
            <select class="pj-input" (change)="pickYear($any($event.target).value)">@for (y of grantYears; track y) { <option [value]="y" [selected]="y === grantYear()">{{ y }}</option> }</select>
          </label>
          @if (checklist()?.can.manage) { <button type="button" class="pj-btn pj-btn-secondary" (click)="growth()">Enter GSDP growth</button> }
        }
      </div>
    </div>
    @if (tab() === 'accounts') {
      <app-fin-table [register]="list" [columns]="columns" label="Published accounts" placeholder="Year, auditor or acknowledgement" one="entry" many="entries" icon="ri-global-line"
        emptyHeading="No accounts recorded" emptyText="Record where earlier years are published, then prepare accounts from these books." (chosen)="openRecord('/publications/' + $event.id)" />
    } @else {
      @if (checklist(); as c) {
        <section class="ptx-home-panel fin-pad" aria-label="Finance Commission conditions">
          <p><pj-tag [tone]="c.met === c.total ? 'done' : 'pending'">{{ c.met }} of {{ c.total }} met</pj-tag> <span class="fin-note">Conditions for grants of {{ c.yearCode }}. Check them against the current guidelines.</span></p>
          <ul class="fin-checks">
            @for (i of c.items; track i.code) {
              <li>
                <div><b>{{ i.title }}</b><span class="fin-note">{{ i.evidence || 'Not confirmed yet' }}</span>
                  @if (i.manual && c.can.manage) { <button type="button" class="pj-link" (click)="confirm(i)">Confirm with evidence</button> }</div>
                <pj-tag [tone]="met[i.status].tone">{{ met[i.status].text }}</pj-tag>
              </li>
            }
          </ul>
          <pj-summary-list [rows]="growthRows()" />
        </section>
      }
    }
    <app-fin-panels [screen]="this" [describe]="describe" />
  `,
})
export class FinPublicationComponent extends FinRegisterScreen implements OnInit {
  readonly tabs = [{ id: 'accounts', label: 'Accounts' }, { id: 'conditions', label: 'Finance Commission' }];
  readonly tab = signal('accounts');
  readonly met = MET;
  readonly grantYears = [1, 0, -1, -2].map((n) => yearCode(thisYear() + n));
  readonly grantYear = signal(yearCode(thisYear()));
  readonly checklist = signal<any>(null);
  readonly years = signal<any[]>([]);
  readonly growthRows = computed<PjSummaryRow[]>(() => {
    const c = this.checklist();
    return c ? [{ label: `State GSDP growth, ${c.growthYear}`, value: c.gsdpGrowth === null ? 'Not entered' : `${c.gsdpGrowth}%` }] : [];
  });
  readonly publicPage = computed(() => `/public/accounts?tenant=${encodeURIComponent(this.access().tenantId || '')}`);
  readonly list = this.register('/publications');
  readonly columns: FinColumn[] = [
    { head: 'Accounts', text: (p) => `${p.yearCode} · ${p.kindName}`, sub: (p) => (p.elsewhere ? 'Published elsewhere' : 'From these books') },
    { head: 'Audit', hide: 'lg', text: (p) => (p.auditor ? `${p.auditor}: ${p.opinionName}` : '—') },
    { head: 'Published', hide: 'md', text: (p) => (p.publishedOn ? this.date(p.publishedOn) : '—') },
    { head: 'National platform', hide: 'md', text: (p) => p.nationalRef || '—' },
    { head: 'Status', tag: (p) => (p.warning ? { tone: 'problem', text: 'Year reopened' } : STATUS[p.status]) },
  ];

  constructor() {
    super();
    effect(() => {
      const tab = this.tab();
      untracked(() => (tab === 'accounts' ? this.list.load() : this.loadChecklist()));
    });
  }

  ngOnInit(): void {
    this.fin.get<any>('/years', { limit: 20 }).subscribe({ next: (p) => this.years.set(p.items) });
  }

  refresh(): void {
    if (this.tab() === 'accounts') this.list.load();
    else this.loadChecklist();
  }

  private loadChecklist(): void {
    this.fin.get('/fc-checklist', { year: this.grantYear() }).subscribe({ next: (c) => this.checklist.set(c), error: (e) => this.failed(e) });
  }

  pickYear(year: string): void {
    this.grantYear.set(year);
    this.loadChecklist();
  }

  confirm(item: any): void {
    this.openForm({
      heading: 'Confirm a condition', submit: 'Save', note: item.title,
      fields: [{ key: 'met', label: 'The condition is met', type: 'checkbox' }, { key: 'evidence', label: 'Evidence: order or reference' }],
      values: { met: true },
      send: (v) => this.post('/fc-checklist/checks', { ...v, code: item.code, yearCode: this.grantYear() }), done: () => 'Saved.',
    });
  }

  growth(): void {
    const year = this.checklist().growthYear;
    this.openForm({
      heading: `GSDP growth for ${year}`, submit: 'Save', note: 'From the state’s published estimates.',
      fields: [{ key: 'gsdpGrowth', label: 'Growth (%)', type: 'number' }],
      values: { gsdpGrowth: this.checklist().gsdpGrowth ?? '' },
      send: (v) => this.put('/fc-checklist/growth', { yearCode: year, gsdpGrowth: v['gsdpGrowth'] }), done: () => 'Saved.',
    });
  }

  private auditFields(always: boolean) {
    const show = always ? undefined : (v: any) => v['kind'] === 'AUDITED';
    return [
      { key: 'auditor', label: 'Auditor', show, optional: always },
      { key: 'opinion', label: 'Opinion', type: 'select' as const, show, optional: always, options: [{ value: 'UNQUALIFIED', label: 'Unqualified' }, { value: 'QUALIFIED', label: 'Qualified' }, { value: 'ADVERSE', label: 'Adverse' }, { value: 'DISCLAIMER', label: 'Disclaimer' }] },
      { key: 'auditedOn', label: 'Date of the audit report', type: 'date' as const, show, optional: always, max: this.today },
    ];
  }

  private kinds() {
    return { key: 'kind', label: 'Accounts', type: 'select' as const, options: [{ value: 'PROVISIONAL', label: 'Provisional' }, { value: 'AUDITED', label: 'Audited' }] };
  }

  prepare(): void {
    const ended = this.years().filter((y) => y.endDate < this.today).map((y) => ({ value: y.id, label: y.code }));
    this.openForm({
      heading: 'Prepare accounts for publication', submit: 'Prepare',
      note: ended.length ? 'The four statements are kept as they stand now. Audited accounts need the year closed. Someone else publishes them.' : 'No year held in these books has ended yet.',
      fields: [{ key: 'yearId', label: 'Financial year', type: 'select', options: ended }, this.kinds(), ...this.auditFields(false)],
      values: { kind: 'PROVISIONAL' },
      send: (v) => this.post('/publications', v), done: (p: any) => `${p.kindName} of ${p.yearCode} are waiting to be published.`,
    });
  }

  elsewhere(): void {
    this.openForm({
      heading: 'Record an earlier year', submit: 'Record', note: 'For years before the books began here.',
      fields: [
        { key: 'yearCode', label: 'Financial year', type: 'select', options: [1, 2, 3, 4].map((n) => ({ value: yearCode(thisYear() - n), label: yearCode(thisYear() - n) })) },
        this.kinds(), { key: 'publishedOn', label: 'Published on', type: 'date', max: this.today }, { key: 'externalUrl', label: 'Web address' }, ...this.auditFields(false),
      ],
      values: { kind: 'AUDITED' },
      send: (v) => this.post('/publications/elsewhere', v), done: (p: any) => `${p.kindName} of ${p.yearCode} are recorded and waiting to be published.`,
    });
  }

  readonly describe = (p: any): FinRecord => ({
    heading: `${p.yearCode} ${p.kindName.toLowerCase()}`,
    tag: STATUS[p.status],
    warnings: p.warning ? [p.warning] : [],
    rows: [
      { label: 'Prepared by', value: this.who(p.preparedBy) }, ...(p.publishedOn ? [{ label: 'Published', value: `${this.date(p.publishedOn)} by ${this.who(p.publishedBy)}` }] : []),
      ...(p.auditor ? [{ label: 'Audit', value: `${p.auditor}: ${p.opinionName}, ${this.date(p.auditedOn)}` }] : []),
      ...(p.externalUrl ? [{ label: 'Web address', value: p.externalUrl }] : []),
      { label: 'National platform', value: p.nationalRef ? `${p.nationalRef}, ${this.date(p.nationalOn)}` : 'No acknowledgement' },
      ...(p.withdrawReason ? [{ label: 'Withdrawn because', value: p.withdrawReason }] : []),
    ],
    lists: p.statements.map((s: any) => ({ title: s.title, items: s.totals.map((t: any) => ({ title: t.label, sub: s.columns[0], amount: signed(t.current) })) })),
    note: p.status === 'PREPARED' ? 'Publishing opens these figures to anyone, without signing in.' : '',
    actions: [
      ...(p.can.publish ? [{ label: 'Publish', main: true, run: () => this.post(`/publications/${p.id}/publish`) }] : []),
      ...(p.can.national ? [{ label: 'Record national submission', open: () => this.openForm({
        heading: 'Submission to the national platform', submit: 'Record', note: 'The platform is not connected: download the file, submit it there and enter the acknowledgement.',
        fields: [{ key: 'reference', label: 'Acknowledgement' }, { key: 'submittedOn', label: 'Submitted on', type: 'date', max: this.today }],
        values: { submittedOn: this.today },
        send: (v) => this.post(`/publications/${p.id}/national`, v), done: () => 'The acknowledgement is recorded.',
      }) }] : []),
      ...(!p.elsewhere ? [{ label: 'Download', download: { path: `/publications/${p.id}/export`, name: `${p.kind.toLowerCase()}-accounts-${p.yearCode}.csv` } }] : []),
      ...(p.can.withdraw ? [{ label: 'Withdraw', ask: 'Why they are withdrawn', run: (reason: string) => this.post(`/publications/${p.id}/withdraw`, { reason }) }] : []),
    ],
  });
}
