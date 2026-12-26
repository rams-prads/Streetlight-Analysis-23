import { Component, OnInit, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { tap } from 'rxjs';
import { TplAction, TplOptions, TplPage, TplTaking, TplTdr } from '../../../core/models/tpl.model';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { TplService } from '../../../core/services/tpl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { Ask, AskDialogComponent } from '../../../shared/register';
import { PJ_UI, PjRegister, PjSummaryRow } from '../../../shared/ui';
import { TplMapComponent } from '../parts/tpl-map.component';
import { TplToolsComponent } from '../parts/tpl-tools.component';
import { actAsk } from '../tpl-fields';
import { TDR_TONE, transferAsk, useAsk } from '../tpl-registers';
import { ROAD_KEY, TAKING_TONE, roadMarks } from '../sections/tpl-road.component';
import { metres, num, rupees, sqMetres } from '../tpl-utils';
import { objectAsk } from './tpl-draft-plans.component';

const KEY = ROAD_KEY.map((k) => (k.token === '--pj-land-commercial' ? { ...k, en: 'Your land it needs', te: 'కావాల్సిన మీ భూమి' } : k));

/** A person's own land that a road needs, with what they may choose for it, and the development rights they hold: what is left, and what was sold or used. */
@Component({
  selector: 'app-tpl-land',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, TplMapComponent, TplToolsComponent],
  template: `
    <app-tpl-tools #tools [o]="o()" [te]="te()" (navigate)="navigate.emit($event)" />
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t }}</span><button type="button" class="pj-btn pj-btn-tertiary" (click)="done.set('')">{{ L('Dismiss', 'మూసివేయండి') }}</button></div> }
    @if (failed()) { <pj-error-state [te]="te()" [heading]="L('We could not load your land', 'మీ భూమి వివరాలు తెరవలేకపోయాం')" (retry)="load()" /> }
    @else if (land(); as rows) {
      <section class="trl-me-sect" aria-labelledby="ml-road"><h2 id="ml-road">{{ L('Land of yours a road needs', 'రోడ్డుకు అవసరమైన మీ భూమి') }}</h2>
        @for (k of rows; track k.takingNo) {
          <article class="uch-card tpl-open-plan" [attr.aria-labelledby]="'l-' + k.takingNo">
            <div class="uch-block-head"><h3 [id]="'l-' + k.takingNo">{{ k.road }}</h3><pj-tag [tone]="tone[k.state] || 'neutral'">{{ te() ? k.stateTextTe : k.stateText }}</pj-tag></div>
            <div class="tpl-open-cols">
              <app-tpl-map [marked]="marks(k)" [legend]="key" [browse]="true" [te]="te()" [start]="{ landUse: false, areas: false, roads: false }" [label]="L('Map of your land on ', 'మీ భూమి మ్యాప్: ') + k.road" height="min(50vh, 400px)" />
              <div class="uch-side">
                <p class="tpl-land-size"><b>{{ sqm(k.givenSqm ?? k.areaSqm) }}</b> {{ L('of your ' + sqm(k.plotSqm) + ' plot', 'మీ ' + sqm(k.plotSqm) + ' స్థలంలో') }}</p>
                @if (k.buildingHit && k.state !== 'GIVEN') { <p class="tpl-hint"><app-icon name="ri-error-warning-line" [size]="16"></app-icon> {{ L('A part of your building stands on it.', 'మీ భవనంలో కొంత భాగం దీనిపై ఉంది.') }}</p> }
                <pj-summary-list [rows]="facts(k)" />
                @if (k.approximate && k.state !== 'GIVEN') { <p class="tpl-hint"><app-icon name="ri-ruler-2-line" [size]="16"></app-icon> {{ L('Read from the map. It is measured before the deed.', 'మ్యాప్ ప్రకారం. దస్తావేజుకు ముందు కొలుస్తారు.') }}</p> }
                <div class="pj-btn-row">
                  @for (a of k.actions; track a.code) { <button type="button" class="pj-btn" [class.pj-btn-main]="$first && !k.choiceText" [class.pj-btn-secondary]="!$first || !!k.choiceText" [disabled]="!!a.locked" [title]="a.locked || ''" (click)="step(k, a)">{{ a.code === 'CHOOSE' && k.choiceText ? L('Change your choice', 'మీ ఎంపిక మార్చండి') : (te() && a.labelTe) || a.label }}</button> }
                  @if (k.canObject) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(object(k))">{{ L('Send an objection', 'అభ్యంతరం పంపండి') }}</button> }
                  @if (k.noticeNo) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="tools.paper('taking', k.takingNo)">{{ L('See the notice', 'నోటీసు చూడండి') }}</button> }
                </div>
              </div>
            </div>
          </article>
        } @empty { <p class="uch-none">{{ L('No road needs any of your land.', 'ఏ రోడ్డుకూ మీ భూమి అవసరం లేదు.') }}</p> }
      </section>
      <section class="trl-me-sect" aria-labelledby="ml-tdr"><h2 id="ml-tdr">{{ L('Your development rights', 'మీ అభివృద్ధి హక్కులు') }}</h2>
        @let r = list;
        @if (r.total() > r.limit() || r.narrowed()) { <pj-filter-bar [searchLabel]="L('Search your certificates', 'మీ పత్రాలలో వెతకండి')" [placeholder]="L('Certificate or deed', 'పత్రం లేదా దస్తావేజు')" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" /> }
        @for (t of r.rows(); track t.tdrNo) {
          <article class="uch-card tpl-right" [attr.aria-labelledby]="'t-' + t.tdrNo">
            <div class="uch-block-head"><div><h3 [id]="'t-' + t.tdrNo">{{ te() ? t.whyTextTe : t.whyText }}</h3><span class="ptx-muted pj-mono">{{ t.tdrNo }}</span></div><pj-tag [tone]="tdrTone[t.state]">{{ te() ? t.stateTextTe : t.stateText }}</pj-tag></div>
            <div class="tpl-right-left"><p><b>{{ sqm(t.leftSqm) }}</b> {{ L('left of ' + sqm(t.rightsSqm), 'మిగిలింది, మొత్తం ' + sqm(t.rightsSqm)) }}</p>
              <span class="tpl-right-bar" role="img" [attr.aria-label]="L(share(t) + '% left', share(t) + '% మిగిలింది')"><i [style.width.%]="share(t)"></i></span>
              @if (worth(t)) { <p class="ptx-muted">{{ L('Worth about ' + rupees(t.worth) + ' on the day’s land value', 'నేటి భూమి విలువ ప్రకారం సుమారు ' + rupees(t.worth)) }}</p> }</div>
            @if (full()[t.tdrNo]; as f) {
              @for (w of f.waiting || []; track w.appNo) { <div class="ptx-alert warn" role="status"><div>{{ L('Building ' + w.appNo + ' still needs ' + sqm(num(w.rest)) + ' of these rights before anyone lives in it.', 'భవనం ' + w.appNo + 'లో నివసించే ముందు ఇంకా ' + sqm(num(w.rest)) + ' హక్కులు కావాలి.') }}</div></div> }
              @if (f.ledger?.length) { <details class="tpl-why"><summary>{{ L('Where it came from and went', 'వచ్చినవి, వినియోగించినవి') }}</summary>
                <ul class="uch-lines">@for (e of f.ledger; track $index) { <li><div><b>{{ te() ? e.kindTextTe : e.kindText }}</b><small>{{ date(e.at, lang()) }}. {{ e.text }}</small></div><span><b>{{ e.sqm < 0 ? '– ' : '' }}{{ sqm(size(e.sqm)) }}</b><small>{{ L('left', 'మిగిలింది') }} {{ sqm(e.left) }}</small></span></li> }</ul></details> }
              <div class="pj-btn-row">
                @for (w of f.waiting || []; track w.appNo) { <button type="button" class="pj-btn pj-btn-main" (click)="asking.set(use(f, te(), w.appNo, w.rest))">{{ L('Use the rest', 'మిగిలినది వినియోగించండి') }}</button> }
                @if (f.can?.use) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(use(f, te()))">{{ L('Use it on a building', 'భవనంపై వినియోగించండి') }}</button> }
                @if (f.can?.transfer) { <button type="button" class="pj-btn pj-btn-secondary" (click)="asking.set(sell(f, te()))">{{ L('Sell or give a part', 'కొంత భాగం బదిలీ చేయండి') }}</button> }
                @if (f.can?.print) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="tools.paper('tdr', t.tdrNo)">{{ L('See the certificate', 'ధృవపత్రం చూడండి') }}</button> }
              </div>
            }
          </article>
        } @empty { @if (r.loading()) { <pj-skeleton shape="block" height="180px" /> } @else { <p class="uch-none">{{ r.narrowed() ? L('Nothing matches.', 'ఏదీ సరిపోలలేదు.') : L('You hold none. You get them when you give land for a road and choose rights in place of money.', 'మీ వద్ద ఏవీ లేవు. రోడ్డుకు భూమి ఇచ్చి డబ్బుకు బదులు హక్కులు ఎంచుకుంటే వస్తాయి.') }}</p> } }
        @if (r.total() > r.limit() || r.skip()) { <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="certificate" many="certificates" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" /> }
      </section>
    } @else { <pj-skeleton shape="block" height="420px" /> }
    @if (asking(); as a) { <pj-ask [ask]="a" [api]="api" (closed)="answered($event)" /> }
  `,
})
export class TplLandComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly navigate = output<string>();
  readonly api = inject(TplService);
  private i18n = inject(PtxI18nService);
  readonly tools = viewChild.required(TplToolsComponent);
  readonly te = computed(() => this.i18n.lang() === 'te');
  readonly lang = computed<'en' | 'te'>(() => (this.te() ? 'te' : 'en'));
  readonly land = signal<TplTaking[] | null>(null);
  /** Each certificate on the page with its ledger and what may be done with it. */
  readonly full = signal<Record<string, TplTdr>>({});
  readonly list = new PjRegister<TplTdr>((q) => this.api.get<TplPage<TplTdr>>('/tdrs', q).pipe(tap((p) => p.items.forEach((t) => this.open(t.tdrNo)))), {});
  readonly failed = signal(false);
  readonly done = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly tone = TAKING_TONE;
  readonly tdrTone = TDR_TONE;
  readonly key = KEY;
  readonly date = dateText;
  readonly sqm = (v: number | null | undefined) => sqMetres(v, this.te());
  readonly rupees = rupees;
  readonly num = (v: any) => num(v) || 0;
  readonly size = Math.abs;
  readonly use = useAsk;
  readonly sell = transferAsk;
  readonly share = (t: TplTdr) => (t.rightsSqm ? Math.round((t.leftSqm / t.rightsSqm) * 100) : 0);
  readonly worth = (t: TplTdr) => t.state === 'ACTIVE' && this.num(t.worth) > 0;

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.failed.set(false);
    this.api.get<TplTaking[]>('/my-land').subscribe({ next: (x) => this.land.set(x), error: () => this.failed.set(!this.land()) });
    this.list.load();
  }

  private open(no: string): void {
    this.api.get<TplTdr>(`/tdrs/${encodeURIComponent(no)}`).subscribe({ next: (t) => this.full.update((all) => ({ ...all, [no]: t })), error: () => undefined });
  }

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  marks(k: TplTaking) {
    return roadMarks(k.strip!, [k], k.road || '');
  }

  facts(k: TplTaking): PjSummaryRow[] {
    const out: [string, string | null | undefined | false][] = [
      [this.L('Property', 'ఆస్తి సంఖ్య'), k.upin], [this.L('Width of the road after', 'తర్వాత రోడ్డు వెడల్పు'), metres(k.plannedWidthM, this.te())], [this.L('You can object until', 'అభ్యంతరాల గడువు'), k.canObject && k.objectionsUntil ? dateText(k.objectionsUntil, this.lang()) : null],
      [this.L('You chose', 'మీ ఎంపిక'), this.te() ? k.choiceTextTe : k.choiceText], [this.L('Deed', 'దస్తావేజు'), k.deedNo && `${k.deedNo}, ${dateText(k.deedOn!, this.lang())}`], [this.L('Money', 'డబ్బు'), k.amount != null && rupees(k.amount)], [this.L('Certificate', 'ధృవపత్రం'), k.tdrNo],
    ];
    return out.filter(([, v]) => v).map(([label, value]) => ({ label, value: value as string }));
  }

  step(k: TplTaking, a: TplAction): void {
    this.asking.set(actAsk(`/takings/${encodeURIComponent(k.takingNo)}`, a, this.te()));
  }

  object(k: TplTaking): Ask {
    return objectAsk({ refType: 'ROAD', planNo: k.workNo, name: k.road || k.workNo, nameTe: null }, this.te());
  }

  answered(r: { text: string } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.done.set(r.text);
    this.load();
  }
}
