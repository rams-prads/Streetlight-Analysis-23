import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { TplAction, TplOptions, TplRoadWork, TplShape, TplTaking } from '../../../core/models/tpl.model';
import { TplService } from '../../../core/services/tpl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText, plural } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { PJ_UI, PjSummaryRow, PjTone } from '../../../shared/ui';
import { UchHistoryComponent, UchPapersComponent } from '../../user-charges/parts/uch-parts';
import { TplMapComponent } from '../parts/tpl-map.component';
import { TplToolsComponent } from '../parts/tpl-tools.component';
import { actAsk } from '../tpl-fields';
import { ROAD_TONE, answerAsk } from '../tpl-registers';
import { can, metres, rupees, sqMetres } from '../tpl-utils';

export const TAKING_TONE: Record<string, PjTone> = { LISTED: 'neutral', TOLD: 'pending', CHOSEN: 'info', GIVEN: 'done', LEFT_OUT: 'neutral' };
/** What the colours of the road's own shapes mean: the plots by how far each has come, and the land the road will take. */
export const ROAD_KEY = [
  { token: '--pj-problem-ink', look: '', en: 'The road when widened', te: 'వెడల్పు తర్వాత రోడ్డు' }, { token: '--pj-land-commercial', look: '', en: 'Plots to give land', te: 'భూమి ఇవ్వాల్సినవి' }, { token: '--pj-land-green', look: '', en: 'Land given', te: 'భూమి ఇచ్చినవి' },
];
export function roadMarks(strip: TplRoadWork['strip'], takings: Pick<TplTaking, 'takingNo' | 'geometry' | 'state' | 'upin' | 'owner' | 'areaSqm'>[], name: string): TplShape[] {
  return [
    ...takings.map((k) => ({ id: k.takingNo, label: `${k.owner || k.upin}: ${sqMetres(k.areaSqm)}`, geometry: k.geometry, tint: k.state === 'GIVEN' ? '--pj-land-green' : k.state === 'LEFT_OUT' ? '--pj-control-line' : '--pj-land-commercial' })),
    { id: '', label: name, geometry: strip, tint: '--pj-problem-ink' },
  ];
}

/** One road being widened: the strip it needs over the plots on the map, what each owner gives and gets, and the steps from draft to finish. */
@Component({
  selector: 'app-tpl-road',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, TplMapComponent, TplToolsComponent, UchHistoryComponent, UchPapersComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('road-works')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All roads</button>
    <app-tpl-tools #tools [o]="o()" (navigate)="navigate.emit($event)" />
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open this road" (retry)="load()" /> }
    @else if (w(); as x) {
      <header class="uch-card tpl-case-head">
        <div class="tpl-case-name"><h1>{{ x.name }}</h1><p>@if (x.widthM) { {{ metres(x.widthM) }} wide today, } {{ metres(x.plannedWidthM) }} when widened@if (x.wardNumber) {, ward {{ x.wardNumber }}} <span class="pj-mono">{{ x.workNo }}</span></p></div>
        <div class="tpl-case-now"><pj-tag [tone]="tone[x.state]">{{ x.stateText }}</pj-tag><span>{{ line() }}</span></div>
        @if (x.steps.length) { <ol class="tpl-steps" aria-label="Steps of a widening">@for (s of x.steps; track s.code) { <li [class.done]="s.done" [class.now]="s.now" [attr.aria-current]="s.now ? 'step' : null"><span>{{ s.label }}</span></li> }</ol> }
      </header>
      <div class="tpl-plan">
        <div class="tpl-case-map">
          <app-tpl-map [marked]="marks()" [legend]="key" [lit]="lit()" [browse]="true" [start]="{ landUse: false, areas: false, roads: false }" [label]="'Map of ' + x.name + ' and the plots it touches'" height="min(58vh, 520px)" (chosen)="pick($event, true)" />
          <section class="uch-card" aria-labelledby="tr-plots">
            <div class="uch-block-head"><h2 id="tr-plots">Plots that give up land</h2><p class="ptx-muted">{{ sum() }}</p></div>
            @if (x.takings.length > 10 || word()) { <pj-filter-bar searchLabel="Search the plots" placeholder="Owner, property number or address" [(query)]="word" [showFilters]="false" (search)="skip.set(0)" /> }
            <ul class="tpl-takings">@for (k of rows(); track k.takingNo) {
              <li [class.on]="lit() === k.takingNo" [id]="'k-' + k.takingNo">
                <button type="button" class="tpl-taking" [attr.aria-expanded]="lit() === k.takingNo" (click)="pick(k.takingNo)">
                  <span><b>{{ k.owner || 'Owner not known' }}</b><small>{{ k.address || k.upin }}</small></span>
                  <span class="tpl-taking-size"><b>{{ sqm(k.givenSqm ?? k.areaSqm) }}</b><small>of {{ sqm(k.plotSqm) }}</small></span>
                  <pj-tag [tone]="takingTone[k.state] || 'neutral'">{{ k.stateText }}</pj-tag>
                </button>
                @if (lit() === k.takingNo) {
                  <div class="tpl-taking-more">
                    @if (k.buildingHit && k.state !== 'GIVEN') { <p class="tpl-hint"><app-icon name="ri-error-warning-line" [size]="16"></app-icon> A building stands on the land needed.</p> }
                    <pj-summary-list [rows]="facts(k)" />
                    <div class="pj-btn-row">
                      @for (a of k.actions; track a.code) { <button type="button" class="pj-btn" [class.pj-btn-main]="a.tone === 'main' && $first" [class.pj-btn-secondary]="a.tone !== 'danger' && !(a.tone === 'main' && $first)" [class.pj-btn-danger]="a.tone === 'danger'" [disabled]="!!a.locked" [title]="a.locked || ''" (click)="step('/takings/' + k.takingNo, a)">{{ a.label }}</button> }
                      @if (k.noticeNo) { <button type="button" class="pj-btn pj-btn-secondary" (click)="tools.paper('taking', k.takingNo)">See the notice</button> }
                      @if (k.tdrNo) { <button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('tdrs?search=' + k.tdrNo)">Open the certificate</button> }
                      <button type="button" class="pj-btn pj-btn-tertiary" (click)="navigate.emit('check?number=' + k.upin)">Check the plot</button>
                    </div>
                    @for (a of locked(k); track a.code) { <p class="tpl-hint"><app-icon name="ri-lock-line" [size]="14"></app-icon> {{ a.label }}: {{ a.locked }}</p> }
                  </div>
                }
              </li>
            } @empty { <li class="ptx-muted">{{ word() ? 'Nothing matches.' : 'No plot on the map gives up land.' }}</li> }</ul>
            @if (found().length > limit()) { <pj-pagination [total]="found().length" [skip]="skip()" [limit]="limit()" one="plot" many="plots" (skipChange)="skip.set($event)" (limitChange)="limit.set($event); skip.set(0)" /> }
          </section>
          @if (x.objections.length) {
            <section class="uch-card" aria-labelledby="tr-said"><div class="uch-block-head"><h2 id="tr-said">Objections</h2><span class="ptx-muted">{{ x.objectionCount.open ? x.objectionCount.open + ' to answer' : 'All answered' }}</span></div>
              <ul class="uch-lines">@for (s of x.objections; track s.objectionNo) {
                <li><div><b>{{ s.person }}</b><small>{{ s.objectionNo }}, {{ date(s.createdAt) }}</small><p class="tpl-said">{{ s.text }}</p>@if (s.answer) { <p class="tpl-said answer">Answer: {{ s.answer }}</p> }</div>
                  <span class="tpl-said-do"><pj-tag [tone]="s.state === 'OPEN' ? 'pending' : s.state === 'ACCEPTED' ? 'done' : 'neutral'">{{ s.state === 'OPEN' ? 'To answer' : s.state === 'ACCEPTED' ? 'Accepted' : 'Not accepted' }}</pj-tag>@if (s.state === 'OPEN' && may('plans.manage')) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(reply(s))">Answer<span class="pj-sr-only"> {{ s.person }}</span></button> }</span></li>
              }</ul></section>
          }
        </div>
        <div class="uch-side">
          <section class="uch-card" [class.tpl-do]="x.actions.length" aria-labelledby="tr-do"><h2 id="tr-do">{{ x.actions.length ? 'Next step' : 'Where it stands' }}</h2>
            @for (a of x.actions; track a.code) {
              <div class="tpl-act"><button type="button" class="pj-btn" [class.pj-btn-main]="a.tone === 'main'" [class.pj-btn-secondary]="a.tone === 'plain'" [class.pj-btn-danger]="a.tone === 'danger'" [disabled]="!!a.locked" [attr.aria-describedby]="a.locked ? 'rl-' + a.code : null" (click)="step('/road-works/' + x.workNo, a)">{{ a.label }}</button>
                @if (a.locked) { <small [id]="'rl-' + a.code"><app-icon name="ri-lock-line" [size]="14"></app-icon> {{ a.locked }}</small> }</div>
            } @empty { <p>{{ x.state === 'DRAFT' ? 'Waiting for the Commissioner to approve it.' : x.stateText + '.' }}</p> }</section>
          <section class="uch-card" aria-labelledby="tr-about"><h2 id="tr-about">About it</h2>@if (x.reason) { <p>{{ x.reason }}</p> }<pj-summary-list [rows]="about()" />
            @if (x.approximate) { <p class="tpl-hint"><app-icon name="ri-ruler-2-line" [size]="16"></app-icon> Read from the map. The deeds give the measured figures.</p> }
            @if (x.papers.length) { <h3>Papers</h3><app-uch-papers [papers]="x.papers" /> }</section>
          <section class="uch-card" aria-labelledby="tr-hist"><h2 id="tr-hist">What happened</h2><app-uch-history [rows]="x.history" /></section>
        </div>
      </div>
    } @else { <pj-skeleton shape="block" height="120px" /><pj-skeleton shape="block" height="460px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class TplRoadComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly no = input.required<string>();
  readonly navigate = output<string>();
  readonly api = inject(TplService);
  readonly tools = viewChild.required(TplToolsComponent);
  readonly w = signal<TplRoadWork | null>(null);
  readonly failed = signal(false);
  readonly done = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly lit = signal('');
  readonly word = signal('');
  readonly skip = signal(0);
  readonly limit = signal(10);
  readonly tone = ROAD_TONE;
  readonly takingTone = TAKING_TONE;
  readonly key = ROAD_KEY;
  readonly metres = metres;
  readonly sqm = sqMetres;
  readonly date = dateText;
  readonly reply = answerAsk;
  readonly marks = computed(() => roadMarks(this.w()!.strip, this.w()!.takings, `${this.w()!.name}, ${metres(this.w()!.plannedWidthM)} wide`));
  readonly found = computed(() => {
    const w = this.word().trim().toLowerCase(), all = this.w()?.takings || [];
    return w ? all.filter((k) => `${k.owner || ''} ${k.upin} ${k.address || ''} ${k.takingNo}`.toLowerCase().includes(w)) : all;
  });
  readonly rows = computed(() => this.found().slice(this.skip(), this.skip() + this.limit()));
  readonly sum = computed(() => {
    const x = this.w()!;
    return [plural(x.plots, 'plot'), sqMetres(x.areaSqm), x.buildings ? `${plural(x.buildings, 'building')} in the way` : '', ['TAKING', 'DONE'].includes(x.state) ? `${x.given} given` : ''].filter(Boolean).join(', ');
  });
  readonly line = computed(() => {
    const x = this.w()!;
    if (x.closedOn) return `Finished ${dateText(x.closedOn)}`;
    return x.state === 'NOTIFIED' && x.objectionsUntil ? `Objections until ${dateText(x.objectionsUntil)}` : x.state === 'DRAFT' ? 'Seen only by the office' : '';
  });
  readonly about = computed<PjSummaryRow[]>(() => {
    const x = this.w()!, out: [string, string | null | undefined | false][] = [['Council resolution', x.resolutionNo], ['Approved', x.approvedOn && dateText(x.approvedOn)], ['Objections until', x.objectionsUntil && dateText(x.objectionsUntil)], ['Finished', x.closedOn && dateText(x.closedOn)]];
    return out.filter(([, v]) => v).map(([label, value]) => ({ label, value: value as string }));
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<TplRoadWork>(`/road-works/${encodeURIComponent(this.no())}`).subscribe({ next: (x) => this.w.set(x), error: () => this.failed.set(!this.w()) });
  }

  may(...keys: string[]): boolean {
    return can(this.o(), ...keys);
  }

  locked(k: TplTaking): TplAction[] {
    return k.actions.filter((a) => a.locked);
  }

  facts(k: TplTaking): PjSummaryRow[] {
    const out: [string, string | null | undefined | false, boolean?][] = [['Property', k.upin, true], ['Mobile', k.mobile], ['Wants', k.choiceText], ['Deed', k.deedNo && `${k.deedNo}, ${dateText(k.deedOn!)}`], ['Certificate', k.tdrNo, true], ['Money', k.amount != null && rupees(k.amount)], ['Note', k.note]];
    return out.filter(([, v]) => v).map(([label, value, mono]) => ({ label, value: value as string, mono }));
  }

  /** The plot clicked opens in the list; from the map, the list turns to its page. */
  pick(id: string, fromMap = false): void {
    if (!id) return;
    this.lit.set(this.lit() === id && !fromMap ? '' : id);
    const i = this.found().findIndex((k) => k.takingNo === id);
    if (fromMap && i >= 0) {
      this.skip.set(i - (i % this.limit()));
      setTimeout(() => document.getElementById(`k-${id}`)?.scrollIntoView({ block: 'nearest' }));
    }
  }

  step(at: string, a: TplAction): void {
    this.asking.set(actAsk(at, a));
  }

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set(r.text);
    this.load();
  }
}
