import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { TplCaseRow, TplGroup, TplMoney, TplOptions } from '../../../core/models/tpl.model';
import { TplService } from '../../../core/services/tpl.service';
import { dateText, moneyShort, plural } from '../../../shared/format/pj-format';
import { PageHeaderComponent } from '../../../shared/frame/page-header.component';
import { PJ_UI, PjTask } from '../../../shared/ui';
import { UchCityMapComponent, UchMark } from '../../user-charges/parts/uch-city-map.component';
import { greeting } from '../../user-charges/sections/uch-home.component';
import { can, num, rupees } from '../tpl-utils';

interface Queue { page: string; view: string | null; kind: string | null; text: string; count: number; late: number }
export interface TplHome {
  queues: Queue[];
  open: number;
  late: number;
  withApplicant: number;
  finished: number;
  receivedCases: number;
  lateFirst: TplCaseRow[];
  marks: { caseNo: string; title: string; group: TplGroup; kindText: string; stateText: string; waitsText: string; latitude: number; longitude: number; late: boolean }[];
  plan: { planNo: string; name: string; since: string } | null;
  draft: { planNo: string; name: string; until: string; objections: number } | null;
  received?: { amount: TplMoney; receipts: number };
}

/** The key each list keeps its buttons under, when it is not `state`. */
const GROUP_KEY: Record<string, string> = { applications: 'view', violations: 'view', regularise: 'view', visits: 'view', 'day-close': 'status' };
const KINDS: { name: string; pages: string[] }[] = [
  { name: 'Applications', pages: ['applications'] },
  { name: 'On the ground', pages: ['visits', 'enforcement', 'drives', 'goods'] },
  { name: 'Roads and rights', pages: ['road-works', 'tdrs'] },
  { name: 'Plan and rules', pages: ['objections', 'rechecks', 'plans', 'rules'] },
  { name: 'Money', pages: ['changes', 'day-close'] },
];
const ICON: Record<TplGroup, string> = { LAND: 'ri-landscape-line', ADVERTS: 'ri-signal-tower-line', ENFORCE: 'ri-alarm-warning-line' };

/** Where a line of work leads. */
export function queueLink(q: Queue): string {
  const page = q.page === 'enforcement' ? 'violations' : q.page;
  const query = new URLSearchParams({ ...(q.view ? { [GROUP_KEY[page] || 'state']: q.view } : {}), ...(q.kind ? { kinds: q.kind } : {}) }).toString();
  return query && !['visits', 'rules'].includes(page) ? `${page}?${query}` : page;
}

/** What waits, kind of work by kind of work; late first within each. */
export function planWork(queues: Queue[]): { name: string; tasks: PjTask[] }[] {
  return KINDS.map((k) => ({
    name: k.name,
    tasks: queues.map((q, i) => ({ q, i })).filter(({ q }) => k.pages.includes(q.page)).sort((a, b) => b.q.late - a.q.late)
      .map(({ q, i }) => ({ id: String(i), label: q.text, ...(q.late ? { tag: `${q.count}, ${q.late} late`, tone: 'problem' as const } : { count: q.count }) })),
  })).filter((k) => k.tasks.length);
}

/** Staff home (SRS TPL-FR-022): what is late first, what waits for this person, where the open cases are, and the plan in force. */
@Component({
  selector: 'app-tpl-home',
  standalone: true,
  imports: [...PJ_UI, PageHeaderComponent, UchCityMapComponent],
  template: `
    <pj-page-header [title]="hello" [hint]="today" tenancy="Level 2 — City / ULB municipal body">
      @for (a of shortcuts(); track a.go; let first = $first) { <button type="button" class="pj-btn" [class.pj-btn-main]="first" [class.pj-btn-secondary]="!first" (click)="navigate.emit(a.go)">{{ a.text }}</button> }
    </pj-page-header>
    @if (failed()) { <pj-error-state heading="We could not load your home page" (retry)="load()" /> }
    @else if (d(); as h) {
      <div class="pj-figures uch-figures">
        <pj-figure label="Late" [value]="'' + h.late" [context]="h.late ? 'of ' + plural(h.open, 'open application') : 'Nothing is late'" />
        <pj-figure label="Open" [value]="'' + h.open" [context]="h.withApplicant + (h.withApplicant === 1 ? ' waits' : ' wait') + ' for the applicant'" />
        <pj-figure label="Finished this month" [value]="'' + h.finished" [context]="h.receivedCases + ' came in'" />
        @if (h.received; as m) { <pj-figure label="Received this month" [value]="short(m.amount)" [exact]="rupees(m.amount)" [context]="plural(m.receipts, 'receipt')" /> }
      </div>
      <div class="uch-home tpl-home">
        <div class="uch-side">
          <section class="uch-card" aria-labelledby="th-map"><div class="uch-block-head"><h2 id="th-map">Open applications and cases</h2><p class="ptx-muted">Late ones are marked in red</p></div>
            @if (marks().length) { <app-uch-city-map [marks]="marks()" label="Map of open applications and cases" height="min(58vh, 480px)" (go)="navigate.emit($event)" /> } @else { <pj-empty-state icon="ri-map-pin-line" heading="Nothing open on the map" text="Applications appear where their land is." /> }</section>
          <section class="uch-card" aria-labelledby="th-plan"><h2 id="th-plan">The plan</h2>
            @if (h.plan; as p) { <p><button type="button" class="pj-row-link" (click)="navigate.emit('plans/' + p.planNo)">{{ p.name }}</button> in force since {{ date(p.since) }}.</p> } @else { <p class="ptx-muted">No master plan is in force yet.</p> }
            @if (h.draft; as p) { <p><button type="button" class="pj-row-link" (click)="navigate.emit('plans/' + p.planNo)">{{ p.name }}</button> open for objections until {{ date(p.until) }}, {{ plural(p.objections, 'objection') }} so far.</p> }</section>
        </div>
        <div class="uch-side">
          @if (h.lateFirst.length) {
            <section class="uch-card" aria-labelledby="th-late"><div class="uch-block-head"><h2 id="th-late">Late the longest</h2>@if (h.late > h.lateFirst.length) { <button type="button" class="pj-link" (click)="navigate.emit('applications?view=late')">All {{ h.late }}</button> }</div>
              <ul class="uch-lines">@for (c of h.lateFirst; track c.caseNo) { <li><div><button type="button" class="pj-row-link" (click)="navigate.emit('applications/' + c.caseNo)">{{ c.title }}</button><small>{{ c.kindText }}, waits for {{ c.waitsText }}</small></div><span class="uch-bad">{{ plural(c.daysLate, 'day') }}</span></li> }</ul></section>
          }
          <section class="uch-card" aria-labelledby="th-wait"><h2 id="th-wait">Needs your attention</h2>
            @for (k of work(); track k.name) { <div class="uch-kind"><h3>{{ k.name }}</h3><pj-task-list [tasks]="k.tasks" (open)="openTask($event)" /></div> }
            @empty { <pj-empty-state icon="ri-checkbox-circle-line" heading="Nothing is waiting for you" text="New work appears here as it comes in." /> }</section>
        </div>
      </div>
    } @else {
      <div class="pj-figures uch-figures" aria-hidden="true">@for (i of [1, 2, 3, 4]; track i) { <pj-skeleton shape="block" height="112px" /> }</div>
      <div class="uch-home tpl-home" aria-busy="true"><pj-skeleton shape="block" height="480px" /><pj-skeleton shape="block" height="480px" /></div>
    }
  `,
})
export class TplHomeComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly navigate = output<string>();
  private api = inject(TplService);
  readonly d = signal<TplHome | null>(null);
  readonly failed = signal(false);
  readonly rupees = rupees;
  readonly plural = plural;
  readonly date = dateText;
  readonly short = (v: TplMoney) => moneyShort(num(v));
  readonly hello = greeting(new Date().getHours());
  readonly today = new Date().toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  readonly shortcuts = computed(() => [
    { text: 'Open the visits', go: 'visits', may: 'visits.do', not: 'cases.work' }, { text: 'Check a plot', go: 'check', may: 'check.use' }, { text: 'Take a payment', go: 'collect', may: 'payment.collect' }, { text: 'Applications', go: 'applications', may: 'cases.view' },
  ].filter((a) => can(this.o(), a.may) && !(a.not && can(this.o(), a.not))).slice(0, 2));
  readonly work = computed(() => planWork(this.d()?.queues || []));
  readonly marks = computed<UchMark[]>(() => (this.d()?.marks || []).map((m) => ({ id: m.caseNo, kind: 'booking', icon: ICON[m.group], lat: m.latitude, lng: m.longitude, title: m.title, text: `${m.kindText}: ${m.stateText.toLowerCase()}, waits for ${m.waitsText}`, go: `applications/${m.caseNo}`, full: m.late })));

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<TplHome>('/home').subscribe({ next: (h) => this.d.set(h), error: () => this.failed.set(true) });
  }

  openTask(t: PjTask): void {
    this.navigate.emit(queueLink(this.d()!.queues[Number(t.id)]));
  }
}
