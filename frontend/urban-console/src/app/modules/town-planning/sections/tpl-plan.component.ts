import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { TplOptions, TplPlan, TplPlanChoices, TplShape } from '../../../core/models/tpl.model';
import { TplService } from '../../../core/services/tpl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText, plural } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { pointsOfShape } from '../../../shared/ui/shape-map.component';
import { UchHistoryComponent, UchPapersComponent } from '../../user-charges/parts/uch-parts';
import { TplLoadComponent } from '../parts/tpl-load.component';
import { TplMapComponent } from '../parts/tpl-map.component';
import { pieceAsk } from '../tpl-registers';
import { PLAN_TONE, dayFrom } from '../tpl-utils';

const LAYER_TEXT: Record<string, string> = { LANDUSE: 'Land use', ROAD: 'Road', WARD: 'Ward', SURVEY: 'Survey number' };
type Piece = TplPlan['features'][number];

/** One plan: everything it changes on the map and in a list, drawn or loaded while it is a draft, then published for objections and approved. */
@Component({
  selector: 'app-tpl-plan',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, TplLoadComponent, TplMapComponent, UchHistoryComponent, UchPapersComponent],
  template: `
    <button type="button" class="pj-link uch-back" (click)="navigate.emit('plans')"><app-icon name="ri-arrow-left-line" [size]="18"></app-icon> All plans</button>
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">Dismiss</button></div> }
    @if (failed()) { <pj-error-state heading="We could not open this plan" (retry)="load()" /> }
    @else if (p(); as x) {
      <header class="uch-card tpl-case-head">
        <div class="tpl-case-name"><h1>{{ x.name }}</h1><p>{{ x.kind === 'MASTER' ? 'Master plan' : 'Change to the plan' }}@if (x.preparedBy) {, prepared by {{ x.preparedBy }}} <span class="pj-mono">{{ x.planNo }}</span></p></div>
        <div class="tpl-case-now"><pj-tag [tone]="tone(x)">{{ x.stateText }}</pj-tag><span>{{ line() }}</span></div>
        <ol class="tpl-steps" aria-label="Steps of a plan">@for (s of steps(); track s.text) { <li [class.done]="s.done" [class.now]="s.now" [attr.aria-current]="s.now ? 'step' : null"><span>{{ s.text }}</span></li> }</ol>
      </header>
      <div class="tpl-plan">
        <div class="tpl-case-map">
          <app-tpl-map [marked]="shown()" [browse]="true" [start]="{ landUse: false, areas: false }" [label]="'Map of what ' + x.name + ' changes'" height="min(62vh, 560px)" (chosen)="pick($event)" (piece)="x.can.edit && change(standing($event))" />
          @if (x.can.edit) { <p class="ptx-muted tpl-hint"><app-icon name="ri-cursor-line" [size]="16"></app-icon> Click a land use or a road of the plan in force to change it here.</p> }
          <section class="uch-card" aria-labelledby="tp-what">
            <div class="uch-block-head"><h2 id="tp-what">What it changes</h2>@if (x.can.edit) { <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="add()">Draw a change</button><button type="button" class="pj-btn pj-btn-secondary" (click)="file.show()">Load a map file</button></div> }</div>
            @if (x.features.length) {
              <pj-filter-bar searchLabel="Search the changes" placeholder="Name, survey number or land use" [(query)]="word" [showFilters]="false" (search)="skip.set(0)" />
              <div class="pj-table-wrap"><table class="pj-table"><caption class="pj-sr-only">What the plan changes</caption><thead><tr><th scope="col">Where</th><th scope="col">Change</th><th scope="col" class="pj-col-md">Outline</th><th scope="col"><span class="pj-sr-only">Actions</span></th></tr></thead>
                <tbody>@for (f of rows(); track f.id) { <tr [class.on]="picked() === f.id"><td><button type="button" class="pj-row-link" (click)="pick(f.id!)">{{ nameOf(f) }}</button><span class="pj-cell-sub">{{ layerText[f.layer!] }}</span></td><td>{{ f.change }}@if (f.note) { <span class="pj-cell-sub">{{ f.note }}</span> }</td><td class="pj-col-md">{{ f.approximate ? 'Approximate' : 'Measured' }}</td>
                  <td class="uch-cell-act">@if (x.can.edit) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="change(f)">Change<span class="pj-sr-only"> {{ nameOf(f) }}</span></button><button type="button" class="pj-btn pj-btn-tertiary" (click)="asking.set(remove(f))">Take out<span class="pj-sr-only"> {{ nameOf(f) }}</span></button> }</td></tr> }
                  @empty { <tr><td colspan="4">Nothing matches.</td></tr> }</tbody></table>
                <pj-pagination [total]="found().length" [skip]="skip()" [limit]="limit()" one="change" many="changes" (skipChange)="skip.set($event)" (limitChange)="limit.set($event); skip.set(0)" /></div>
            } @else { <pj-empty-state icon="ri-map-2-line" heading="Nothing drawn yet" [text]="x.can.edit ? 'Draw the first change, or load the layer the planning authority sent.' : 'This plan has no shapes on the map.'" /> }
          </section>
        </div>
        <div class="uch-side">
          <section class="uch-card" [class.tpl-do]="acts().length" aria-labelledby="tp-do"><h2 id="tp-do">{{ acts().length ? 'Next step' : 'Where it stands' }}</h2>
            @for (a of acts(); track a.text; let first = $first) { <button type="button" class="pj-btn" [class.pj-btn-main]="first && !a.ask.danger" [class.pj-btn-secondary]="!first && !a.ask.danger" [class.pj-btn-danger]="a.ask.danger" (click)="asking.set(a.ask)">{{ a.text }}</button> } @empty { <p>{{ x.stateText }}.</p> }
            @if (x.can.publish && !x.features.length) { <p class="ptx-muted">Add what it changes before you publish it.</p> }
            @if (x.objections.all) { <button type="button" class="pj-link" (click)="navigate.emit('objections?search=' + x.planNo + '&state=')">{{ plural(x.objections.all, 'objection') }}@if (x.objections.open) {, {{ x.objections.open }} to answer}</button> }
            @if (x.caseNo) { <button type="button" class="pj-link" (click)="navigate.emit('applications/' + x.caseNo)">From application {{ x.caseNo }}</button> }
          </section>
          <section class="uch-card" aria-labelledby="tp-about"><h2 id="tp-about">About it</h2>@if (x.about) { <p>{{ x.about }}</p> }<pj-summary-list [rows]="facts()" />@if (x.papers.length) { <h3>Papers</h3><app-uch-papers [papers]="x.papers" /> }</section>
          <section class="uch-card" aria-labelledby="tp-hist"><h2 id="tp-hist">What happened</h2><app-uch-history [rows]="x.history" /></section>
        </div>
      </div>
      <app-tpl-load #file what="plan" [planNo]="x.planNo" [kinds]="layers()" (loaded)="load()" />
    } @else { <pj-skeleton shape="block" height="120px" /><pj-skeleton shape="block" height="460px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class TplPlanComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly no = input.required<string>();
  readonly navigate = output<string>();
  readonly api = inject(TplService);
  readonly file = viewChild.required(TplLoadComponent);
  readonly p = signal<TplPlan | null>(null);
  readonly choices = signal<TplPlanChoices | null>(null);
  readonly failed = signal(false);
  readonly done = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly picked = signal('');
  readonly word = signal('');
  readonly skip = signal(0);
  readonly limit = signal(10);
  readonly layerText = LAYER_TEXT;
  readonly plural = plural;
  readonly layers = computed(() => (this.choices()?.layers || []) as { code: string; name: string }[]);
  readonly found = computed(() => {
    const w = this.word().trim().toLowerCase(), all = this.p()?.features || [];
    return w ? all.filter((f) => `${f.name || ''} ${f.key || ''} ${f.kindName || ''} ${f.change}`.toLowerCase().includes(w)) : all;
  });
  readonly rows = computed(() => this.found().slice(this.skip(), this.skip() + this.limit()));
  /** The one picked in the list stands out on the map. */
  readonly shown = computed<TplShape[]>(() => (this.p()?.features || []).map((f) => ({ ...f, problem: f.takesAway || f.id === this.picked() })));
  readonly line = computed(() => {
    const x = this.p()!;
    if (x.state === 'OBJECTIONS') return x.openNow ? `People can object until ${dateText(x.objectionsUntil!)}` : `Objections closed on ${dateText(x.objectionsUntil!)}`;
    if (x.state === 'APPROVED') return `Starts on ${dateText(x.effectiveFrom!)}`;
    return x.effectiveFrom ? `Since ${dateText(x.effectiveFrom)}` : x.endNote || 'Seen only by the office';
  });
  readonly steps = computed(() => {
    const x = this.p()!, at = { DRAFT: 0, OBJECTIONS: 1, APPROVED: 2, IN_FORCE: 4, REPLACED: 4, WITHDRAWN: -1 }[x.state] ?? 0;
    return ['Drawn', 'Open for objections', 'Approved', 'In force'].map((text, i) => ({ text, done: i < at, now: i === at }));
  });
  readonly facts = computed<PjSummaryRow[]>(() => {
    const x = this.p()!, out: [string, string | null | undefined][] = [['Order or letter', x.source], ['Published', x.publishedOn && dateText(x.publishedOn)], ['Council resolution', x.resolutionNo && `${x.resolutionNo}, ${dateText(x.resolutionOn!)}`], ['Government notification', x.notificationNo], ['Approved by', x.approvedBy], ['Started by', x.createdBy]];
    return out.filter(([, v]) => v).map(([label, value]) => ({ label, value: value! }));
  });
  readonly acts = computed<{ text: string; ask: Ask }[]>(() => {
    const x = this.p()!, at = `/plans/${encodeURIComponent(x.planNo)}`, out: { text: string; ask: Ask }[] = [];
    if (x.can.publish && x.features.length) out.push({ text: 'Publish it for objections', ask: { heading: `Publish ${x.name}`, intro: 'Everyone can see it and send an objection. It cannot be redrawn after this.', path: `${at}/publish`, saveText: 'Publish it', fields: [{ key: 'days', label: 'Days to object', kind: 'number', min: 1, max: 365, optional: true, hint: 'Left empty, the days set by the city' }] } });
    if (x.can.approve) out.push({ text: 'Approve it', ask: {
      heading: `Approve ${x.name}`, intro: x.objections.open ? `${plural(x.objections.open, 'objection')} still to be answered.` : 'From its day, the map and every check follow it.', path: `${at}/approve`, saveText: 'Approve the plan',
      fields: [{ key: 'resolutionNo', label: 'Council resolution number', kind: 'text', min: 2 }, { key: 'resolutionOn', label: 'Date of the resolution', kind: 'date', max: dayFrom(0) }, { key: 'notificationNo', label: 'Government notification number', kind: 'text', optional: true }, { key: 'effectiveFrom', label: 'In force from', kind: 'date', value: dayFrom(0), min: dayFrom(0) }],
    } });
    if (x.can.withdraw) out.push({ text: 'Withdraw it', ask: { heading: `Withdraw ${x.name}`, intro: 'It stays in the record and changes nothing.', path: `${at}/withdraw`, saveText: 'Withdraw it', danger: true, fields: [{ key: 'reason', label: 'Why', kind: 'long', min: 5 }] } });
    return out;
  });

  ngOnInit(): void {
    this.load();
    this.api.get<TplPlanChoices>('/plans/choices').subscribe({ next: (c) => this.choices.set(c), error: () => undefined });
  }

  load(): void {
    this.failed.set(false);
    this.api.get<TplPlan>(`/plans/${encodeURIComponent(this.no())}`).subscribe({ next: (x) => this.p.set(x), error: () => this.failed.set(!this.p()) });
  }

  tone(x: TplPlan) {
    return PLAN_TONE[x.state] || 'neutral';
  }

  nameOf(f: TplShape): string {
    return f.name || (f.layer === 'SURVEY' ? `Survey number ${f.key}` : f.kindName || f.key || '');
  }

  pick(id: string): void {
    this.picked.set(this.picked() === id ? '' : id);
    const at = this.found().findIndex((f) => f.id === id);
    if (at >= 0) this.skip.set(at - (at % this.limit()));
  }

  add(): void {
    if (this.choices()) this.asking.set(pieceAsk(this.no(), this.choices()!));
  }

  /** What stands today at the place clicked; when the draft already changes it, that change is opened. */
  standing(f: TplShape): TplShape {
    return this.p()!.features.find((x) => x.layer === f.layer && x.key === f.key) || f;
  }

  change(f: TplShape | Piece): void {
    if (this.choices()) this.asking.set(pieceAsk(this.no(), this.choices()!, f as any, pointsOfShape(f.geometry)));
  }

  remove(f: Piece): Ask {
    return { heading: `Take out ${this.nameOf(f)}`, intro: 'The draft no longer changes it. What stands today is not touched.', path: `/plans/${encodeURIComponent(this.no())}/pieces/${f.id}/remove`, saveText: 'Take it out', danger: true, fields: [] };
  }

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set(r.text);
    this.load();
  }
}
