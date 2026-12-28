import { AfterViewInit, Component, computed, inject, output, signal, viewChild } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { BpmService } from '../../../core/services/bpm.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PJ_UI } from '../../../shared/ui';
import { TplAnswerComponent } from '../../town-planning/parts/tpl-answer.component';
import { BpmPlace } from '../bpm-drawing';
import { BpmSetup, routeText, rupees, sqm } from '../bpm-utils';
import { BpmPlaceComponent } from './bpm-place.component';

/** Before anyone draws a plan: what may be built on a plot, the largest building the rules allow there, its fees and whom else to ask. */
@Component({
  selector: 'app-bpm-check',
  standalone: true,
  imports: [...PJ_UI, IconComponent, BpmPlaceComponent, TplAnswerComponent],
  template: `
    <div class="tpl bpm-plot">
      <section class="bpm-plot-map">
        <div class="bpm-plot-ask">
          <pj-field label="To build"><select class="pj-input" [value]="use()" (change)="use.set($any($event.target).value)"><option value="">Anything</option>@for (u of setup()?.uses || []; track u.code) { <option [value]="u.code">{{ u.en }}</option> }</select></pj-field>
          <pj-field label="Plot area (sq m)"><input class="pj-input" type="number" min="1" inputmode="decimal" [placeholder]="mapped() ? 'From the map: ' + mapped() : 'If the map has none'" (change)="plot.set(+$any($event.target).value || null)" /></pj-field>
        </div>
        <app-bpm-place #place [use]="use()" [plotSqm]="plot()" [browse]="true" [say]="false" height="max(340px, calc(100vh - 370px))" (found)="got.set($event)" />
      </section>
      <section class="ptx-home-panel bpm-plot-side" aria-live="polite" [attr.aria-busy]="place.busy()">
        @if (place.problem()) { <pj-empty-state icon="ri-map-pin-line" heading="We could not check this place" [text]="place.problem()" /> }
        @else if (got()?.plan; as a) {
          <app-tpl-answer [answer]="a" />
          @if (got()!.largest; as l) {
            <section class="bpm-most" aria-labelledby="bp-most">
              <h3 id="bp-most">About the largest {{ useName(l.use) }} allowed</h3>
              <dl class="tpl-facts">
                <div><dt>Height</dt><dd>{{ l.heightM }} m<small>{{ l.floors }} {{ l.floors === 1 ? 'floor' : 'floors' }}</small></dd></div>
                <div><dt>Built-up area</dt><dd>{{ size(l.builtUpSqm) }}<small>{{ size(l.groundCoverSqm) }} on the ground</small></dd></div>
                <div><dt>Parking</dt><dd>{{ l.parking ? l.parking + (l.parking === 1 ? ' space' : ' spaces') : 'None needed' }}</dd></div>
                <div><dt>Fees</dt><dd>{{ money(l.fee) }}<small>{{ route(l.route) }}</small></dd></div>
              </dl>
              @if (l.outsideLayout) { <p class="bpm-small">{{ money(l.outsideLayout) }} more is due where the plot is not in an approved layout.</p> }
              <details class="tpl-more"><summary>What the fees are made of</summary><ul class="bpm-fees">@for (f of l.feeLines; track f.en) { <li><span>{{ f.en }}<small>{{ f.basis }}</small></span><strong>{{ money(f.amount) }}</strong></li> }</ul>@if (l.feesAreSample) { <p class="bpm-sample">Sample rates until the city enters its fee schedule.</p> }</details>
            </section>
          } @else if (!a.place.areaSqm && !plot()) { <p class="bpm-small">Give the area of the plot to see how large a building may be, and its fees.</p> }
          @for (t of got()!.rights; track t.tdrNo) { <p class="bpm-small"><app-icon name="ri-exchange-box-line" [size]="18"></app-icon> You hold development rights (TDR) for {{ size(t.leftSqm) }}: {{ t.tdrNo }}.</p> }
          <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" [disabled]="a.verdict === 'NO'" (click)="apply()">Apply for this plot</button></div>
        } @else if (got() && !got()!.known) { <pj-empty-state icon="ri-map-pin-line" heading="The city has not put its plan on the map yet" text="You can still apply: type the zone and the road as in the master plan." /> }
        @else if (place.busy()) { <pj-skeleton shape="block" height="72px" /><pj-skeleton shape="block" height="180px" /> }
        @else { <div class="tpl-start"><app-icon name="ri-map-pin-range-line" [size]="32"></app-icon><h2>Find a plot to see what may be built there</h2><p>Search by property, land or survey number, or click the plot. You see the zone, the height, the gaps to leave, what nearby limits it, about how large a building may be and what applying costs.</p></div> }
      </section>
    </div>
  `,
})
export class BpmCheckComponent implements AfterViewInit {
  readonly navigate = output<string>();
  private bpm = inject(BpmService);
  private query = inject(ActivatedRoute).snapshot.queryParamMap;
  private place = viewChild.required(BpmPlaceComponent);
  readonly setup = signal<BpmSetup | null>(null);
  readonly got = signal<BpmPlace | null>(null);
  readonly use = signal('');
  readonly plot = signal<number | null>(null);
  readonly size = sqm;
  readonly money = rupees;
  readonly route = routeText;
  readonly mapped = computed(() => { const p = this.got()?.plan?.place; return p?.areaSqm && !p.isPoint ? Math.round(p.areaSqm) : null; });

  ngAfterViewInit(): void {
    this.bpm.get<BpmSetup>('/setup').subscribe({ next: (s) => this.setup.set(s), error: () => undefined });
    const no = this.query.get('number');
    if (no) setTimeout(() => this.place().find(no));
  }

  useName(code: string): string {
    return (this.setup()?.uses.find((u) => u.code === code)?.en || 'building').toLowerCase();
  }

  /** The form opens at the same place, for the same kind of building. */
  apply(): void {
    const p = this.got()!.plan!.place, use = this.use() || this.got()!.largest?.use, number = p.upin || p.parcelNo || p.surveyNo;
    this.navigate.emit('apply?' + new URLSearchParams({ ...(number ? { number } : { lat: String(p.latitude), lng: String(p.longitude) }), ...(use ? { use } : {}), ...(this.plot() ? { plot: String(this.plot()) } : {}) }));
  }
}
