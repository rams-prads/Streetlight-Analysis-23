import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { TplAnswer, TplChoice, TplOptions } from '../../../core/models/tpl.model';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { TplService } from '../../../core/services/tpl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { Ask, AskDialogComponent, refusalText } from '../../../shared/register';
import { PJ_UI } from '../../../shared/ui';
import { pointsOfShape } from '../../../shared/ui/shape-map.component';
import { TplAnswerComponent } from '../parts/tpl-answer.component';
import { TplMapComponent } from '../parts/tpl-map.component';
import { TplFound, TplSearchComponent } from '../parts/tpl-search.component';
import { openAsk } from '../tpl-fields';
import { num, rupees } from '../tpl-utils';

interface Choices { uses: TplChoice[]; landUses: TplChoice[]; centre: [number, number] | null; certificateFee: string; certificateMonths: number }

/** Check a plot (SRS TPL-FR-003): the plan on a large map; a plot clicked or searched for is answered beside it, with each rule and its source. */
@Component({
  selector: 'app-tpl-check',
  standalone: true,
  imports: [...PJ_UI, AskDialogComponent, IconComponent, TplAnswerComponent, TplMapComponent, TplSearchComponent],
  template: `
    @if (done(); as t) { <div class="ptx-alert ptx-notice ok" role="status"><span>{{ t.text }}</span><button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('applications/' + t.no)">{{ L('Open it', 'తెరవండి') }}</button></div> }
    <div class="tpl-asked" role="search">
      <div class="tpl-inline wide"><span>{{ L('Find the land', 'స్థలం వెతకండి') }}</span><app-tpl-search [te]="te()" (chosen)="found($event)" /></div>
      <label class="tpl-inline"><span>{{ L('To build', 'నిర్మించేది') }}</span><select class="pj-input" [value]="use()" (change)="use.set($any($event.target).value); again()"><option value="">{{ L('Anything', 'ఏదైనా') }}</option>@for (u of choices()?.uses || []; track u.code) { <option [value]="u.code">{{ (te() && u.nameTe) || u.name }}</option> }</select></label>
      <label class="tpl-inline short"><span>{{ L('Height (m)', 'ఎత్తు (మీ.)') }}</span><input class="pj-input" type="number" min="1" max="300" inputmode="decimal" [value]="height()" (change)="height.set($any($event.target).value); again()" /></label>
    </div>
    <div class="tpl-check">
      <div class="tpl-check-map"><app-tpl-map [browse]="true" [pick]="true" [plot]="answer()?.plot" [centre]="choices()?.centre || null" [te]="te()" [label]="L('Planning map. Click a plot to check it.', 'ప్రణాళిక మ్యాప్. పరిశీలించడానికి స్థలంపై నొక్కండి.')" height="100%" (picked)="at($event)" /></div>
      <section class="uch-card tpl-check-side" aria-live="polite" [attr.aria-busy]="busy()">
        @if (problem()) { <pj-empty-state icon="ri-map-pin-line" [heading]="L('We could not check this place', 'ఈ స్థలాన్ని పరిశీలించలేకపోయాం')" [text]="problem()" /> }
        @else if (answer(); as a) {
          <app-tpl-answer [answer]="a" [te]="te()" />
          <div class="pj-btn-row tpl-check-acts">
            @if (mayAsk()) { <button type="button" class="pj-btn pj-btn-main" (click)="certificate()">{{ L('Get a signed certificate', 'సంతకం చేసిన ధృవపత్రం పొందండి') }}</button><span class="ptx-muted">{{ feeLine() }}</span> }
          </div>
        } @else if (busy()) { <pj-skeleton shape="block" height="72px" /><pj-skeleton shape="block" height="180px" /><pj-skeleton shape="block" height="120px" /> }
        @else {
          <div class="tpl-start"><app-icon name="ri-map-pin-range-line" [size]="32"></app-icon><h2>{{ L('Click a plot to see what may be built there', 'ఒక స్థలంపై నొక్కి, అక్కడ ఏమి నిర్మించవచ్చో చూడండి') }}</h2>
            <p>{{ L('Or search by property number, survey number or address. You get the zone, height, gaps, and anything nearby that limits building, each with the rule behind it.', 'లేదా ఆస్తి సంఖ్య, సర్వే సంఖ్య, చిరునామాతో వెతకండి. జోన్, ఎత్తు, వదలాల్సిన ఖాళీ, సమీపంలోని పరిమితులు, వాటి నియమాలు కనిపిస్తాయి.') }}</p></div>
        }
      </section>
    </div>
    @if (asking(); as x) { <pj-ask [ask]="x" [api]="api" (closed)="asked($event)" /> }
  `,
})
export class TplCheckComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly navigate = output<string>();
  readonly api = inject(TplService);
  private i18n = inject(PtxI18nService);
  private query = inject(ActivatedRoute).snapshot.queryParamMap;
  readonly te = computed(() => this.i18n.lang() === 'te');
  readonly choices = signal<Choices | null>(null);
  readonly answer = signal<TplAnswer | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly use = signal('');
  readonly height = signal('');
  readonly asking = signal<Ask | null>(null);
  readonly done = signal<{ text: string; no: string } | null>(null);
  readonly mayAsk = computed(() => this.o().kinds.some((k) => k.kind === 'CERTIFICATE' && k.open));
  readonly feeLine = computed(() => {
    const c = this.choices();
    return c && num(c.certificateFee) ? this.L(`${rupees(c.certificateFee)}, good for ${c.certificateMonths} months`, `${rupees(c.certificateFee)}, ${c.certificateMonths} నెలలు చెల్లుతుంది`) : '';
  });
  private asked_: Record<string, any> | null = null;
  private turn = 0;

  ngOnInit(): void {
    this.api.get<Choices>('/check/choices').subscribe({ next: (c) => this.choices.set(c), error: () => undefined });
    const number = this.query.get('number'), lat = Number(this.query.get('lat')), lng = Number(this.query.get('lng'));
    if (number) this.look({ number });
    else if (lat && lng) this.look({ latitude: lat, longitude: lng });
  }

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  found(f: TplFound): void {
    this.look({ number: f.number });
  }

  at(p: { latitude: number; longitude: number }): void {
    this.look(p);
  }

  again(): void {
    if (this.asked_) this.look(this.asked_);
  }

  /** Only the newest question is answered: a slow answer never replaces a later one. */
  private look(place: Record<string, any>): void {
    const turn = ++this.turn;
    this.asked_ = place;
    this.busy.set(true);
    this.problem.set('');
    this.api.post<TplAnswer>('/check', { ...place, use: this.use() || null, heightM: Number(this.height()) || null }).subscribe({
      next: (a) => { if (turn === this.turn) { this.busy.set(false); this.answer.set(a); } },
      error: (e) => { if (turn === this.turn) { this.busy.set(false); this.problem.set(refusalText(e)); } },
    });
  }

  certificate(): void {
    const a = this.answer()!, p = a.place;
    this.api.get<any>('/case-kinds/CERTIFICATE/form').subscribe({
      next: (f) => {
        const number = p.upin || p.surveyNo || '';
        // a plot with no number of its own is sent as it was drawn or clicked
        this.asking.set(openAsk(f, number ? { number } : { plot: pointsOfShape(a.plot) }, this.te()));
      },
      error: (e) => this.problem.set(refusalText(e)),
    });
  }

  asked(r: { text: string; answer: any } | null): void {
    this.asking.set(null);
    if (r) this.done.set({ text: r.text, no: r.answer.caseNo });
  }
}
