import { Component, ElementRef, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { TplOptions, TplShape } from '../../../core/models/tpl.model';
import { TplService } from '../../../core/services/tpl.service';
import { plural } from '../../../shared/format/pj-format';
import { FrameContextService } from '../../../shared/frame/frame-context.service';
import { refusalText } from '../../../shared/register';
import { PJ_UI, PjSummaryRow } from '../../../shared/ui';
import { ShapeGeometry } from '../../../shared/ui/shape-map.component';
import { downloadCsv, printArea } from '../../property-tax/ptx-utils';
import { TplMapComponent } from '../parts/tpl-map.component';
import { can, sqMetres } from '../tpl-utils';

export interface TplAmenity { code: string; name: string; have: number; need: number; short: number; withinM: number; reachedPercent: number | null }
export interface TplWard {
  wardId: string; wardNumber: number; wardName: string; people: number; counted: boolean; homes: number; areaHa: number | null; perHa: number | null; amenities: TplAmenity[]; short: number; farUsed: number | null;
  permits: number; permitSqm: number; layouts: number; violations: number; changed: number; changedSqm: number; geometry: ShapeGeometry | null; approximate: boolean;
}
export interface TplWards {
  since: string; months: number; norms: { code: string; name: string; peoplePerOne: number; withinM: number }[]; peopleSource: string; wards: TplWard[];
  places: { code: string; name: string; longitude: number; latitude: number; approximate: boolean; wardNumber: number | null }[]; totals: { people: number; short: number; permits: number; permitSqm: number; changedSqm: number };
}

const LEVEL = [{ token: '--pj-teal-ink', text: 'Has enough' }, { token: '--pj-saffron', text: 'One or two short' }, { token: '--pj-problem-ink', text: 'Three or more short' }];
/** How far a ward is from what the city says it should have: 0 enough, 1 a little short, 2 well short. */
export const levelOf = (short: number): 0 | 1 | 2 => (short < 1 ? 0 : short < 3 ? 1 : 2);
/** What a ward lacks of one kind, or of every kind. */
export const shortOf = (w: Pick<TplWard, 'short' | 'amenities'>, code: string): number => (code ? w.amenities.find((a) => a.code === code)?.short || 0 : w.short);
/** "2 schools, 1 clinic or hospital": what is missing, in words. */
const ONE: Record<string, [string, string]> = { SCHOOL: ['school', 'schools'], HOSPITAL: ['clinic', 'clinics'], PARK: ['park', 'parks'], MARKET: ['market', 'markets'] };
export function lacksText(w: Pick<TplWard, 'amenities'>, code = ''): string {
  return w.amenities.filter((a) => a.short && (!code || a.code === code)).map((a) => (ONE[a.code] ? plural(a.short, ...ONE[a.code]) : `${a.short} ${a.name.toLowerCase()}`)).join(', ');
}

/**
 * Ward analysis (SRS TPL-FR-006): what each ward has and lacks against the city's own norms, how crowded it is and what is being built. The map is
 * coloured by what is missing; a ward chosen on it or in the list is told in full beside it.
 */
@Component({
  selector: 'app-tpl-wards',
  standalone: true,
  imports: [...PJ_UI, TplMapComponent],
  template: `
    @if (problem()) { <pj-error-state heading="We could not work out the wards" [todo]="problem()" (retry)="load()" /> }
    @else if (d(); as r) {
      <div class="uch-report ptx-print-area">
        <header class="uch-report-head"><b>{{ frame.cityName() }}</b><h1>What each ward has and lacks</h1><p>{{ r.peopleSource }}</p></header>
        <div class="tpl-wards-bar no-print">
          <div class="tpl-tabs" role="group" aria-label="Show on the map">
            <button type="button" [attr.aria-pressed]="!kind()" (click)="kind.set('')">Everything <span>{{ r.totals.short }}</span></button>
            @for (n of r.norms; track n.code) { <button type="button" [attr.aria-pressed]="kind() === n.code" (click)="kind.set(n.code)">{{ n.name }} <span>{{ missing(n.code) }}</span></button> }
          </div>
          <span class="uch-period-out"><button type="button" class="pj-btn pj-btn-secondary" (click)="download()">Download</button><button type="button" class="pj-btn pj-btn-secondary" (click)="print()">Print</button></span>
        </div>
        <p class="tpl-when" role="status">{{ said() }}</p>
        <div class="tpl-wards">
          <div class="tpl-wards-map no-print"><app-tpl-map [marked]="marks()" [lit]="chosen()" [legend]="legend" [start]="{ landUse: false, roads: false, areas: false }" label="Wards of the city, coloured by what each lacks" height="100%" (chosen)="choose($event)" /></div>
          <div class="uch-side">
            <ul class="tpl-takings uch-card" aria-label="Wards">
              @for (w of wards(); track w.wardId) {
                <li [class.on]="chosen() === w.wardId" [attr.data-ward]="w.wardId"><button type="button" class="tpl-taking" [attr.aria-expanded]="chosen() === w.wardId" (click)="choose(w.wardId, false)">
                  <span><b>Ward {{ w.wardNumber }}, {{ w.wardName }}</b><small>{{ people(w) }}</small></span>
                  <span class="tpl-ward-lacks"><i [style.background]="'var(' + levels[level(w)].token + ')'" aria-hidden="true"></i>{{ lacks(w) || 'Has enough' }}</span></button>
                  @if (chosen() === w.wardId) {
                    <div class="tpl-taking-more">
                      <ul class="tpl-ward-has">@for (a of w.amenities; track a.code) { <li><span>{{ a.name }}</span><b>{{ a.have }} of {{ a.need }} needed</b><div class="ptx-bar" aria-hidden="true"><i [style.width.%]="a.need ? cap((a.have / a.need) * 100) : 100" [class.short]="a.short"></i></div>@if (a.reachedPercent !== null) { <small>{{ a.reachedPercent }}% of homes are within {{ far(a.withinM) }} of one</small> }</li> }</ul>
                      <h3>Building in the last {{ r.months }} months</h3>
                      <pj-summary-list [rows]="activity(w)" />
                    </div>
                  }
                </li>
              }
            </ul>
          </div>
        </div>
        <section class="uch-block tpl-wards-paper" aria-labelledby="tw-t"><h2 id="tw-t">The wards side by side</h2>
          <div class="pj-table-wrap"><table class="pj-table"><thead><tr><th scope="col">Ward</th><th scope="col" class="pj-num">People</th><th scope="col" class="pj-num">To a hectare</th>@for (n of r.norms; track n.code) { <th scope="col" class="pj-num">{{ n.name }}</th> }<th scope="col" class="pj-num pj-col-md">Floor area to plot</th><th scope="col" class="pj-num pj-col-md">Building permits</th><th scope="col" class="pj-num pj-col-md">Enforcement cases</th></tr></thead>
            <tbody>@for (w of r.wards; track w.wardId) { <tr><td>Ward {{ w.wardNumber }}, {{ w.wardName }}</td><td class="pj-num">{{ w.people.toLocaleString('en-IN') }}</td><td class="pj-num">{{ w.perHa ?? '–' }}</td>@for (a of w.amenities; track a.code) { <td class="pj-num" [class.tpl-late]="a.short">{{ a.have }} of {{ a.need }}</td> }<td class="pj-num pj-col-md">{{ w.farUsed ?? '–' }}</td><td class="pj-num pj-col-md">{{ w.permits }}</td><td class="pj-num pj-col-md">{{ w.violations }}</td></tr> }</tbody></table></div>
          <p class="ptx-muted">The city’s norm: {{ norms() }}. {{ r.peopleSource }} @if (maySet()) { <button type="button" class="pj-link no-print" (click)="navigate.emit('settings')">Change these in Settings</button> }</p>
        </section>
      </div>
    } @else { <pj-skeleton shape="block" height="460px" /> }
  `,
})
export class TplWardsComponent implements OnInit {
  readonly o = input.required<TplOptions>();
  readonly navigate = output<string>();
  private api = inject(TplService);
  private host = inject<ElementRef<HTMLElement>>(ElementRef);
  readonly frame = inject(FrameContextService);
  readonly d = signal<TplWards | null>(null);
  readonly problem = signal('');
  /** One kind of place, or everything. */
  readonly kind = signal('');
  readonly chosen = signal('');
  readonly levels = LEVEL;
  readonly legend = LEVEL.map((l) => ({ token: l.token, look: '', en: l.text, te: l.text }));
  readonly maySet = computed(() => can(this.o(), 'settings.manage'));
  readonly cap = (v: number) => Math.min(100, v);
  readonly far = (m: number) => (m < 1000 ? `${m} m` : `${m / 1000} km`);
  readonly level = (w: TplWard) => levelOf(shortOf(w, this.kind()));
  readonly lacks = (w: TplWard) => { const t = lacksText(w, this.kind()); return t && `Needs ${t}`; };
  /** The wards that lack most come first. */
  readonly wards = computed(() => [...(this.d()?.wards || [])].sort((a, b) => shortOf(b, this.kind()) - shortOf(a, this.kind()) || a.wardNumber - b.wardNumber));
  readonly norms = computed(() => (this.d()?.norms || []).map((n) => `one ${(ONE[n.code] || [n.name.toLowerCase()])[0]} for ${n.peoplePerOne.toLocaleString('en-IN')} people`).join(', '));
  readonly said = computed(() => {
    const r = this.d()!, n = r.wards.filter((w) => shortOf(w, this.kind())).length, what = this.kind() ? this.missing(this.kind()) : r.totals.short;
    const name = this.kind() ? (ONE[this.kind()] || ['', r.norms.find((x) => x.code === this.kind())!.name.toLowerCase()])[1] : 'places';
    return what ? `${what} more ${name} are needed across ${plural(n, 'ward', 'wards')} for ${r.totals.people.toLocaleString('en-IN')} people.` : `Every ward has enough ${name}.`;
  });
  readonly marks = computed<TplShape[]>(() => {
    const r = this.d()!, k = this.kind();
    return [
      ...r.wards.filter((w) => w.geometry).map((w) => ({ id: w.wardId, tint: LEVEL[this.level(w)].token, label: `Ward ${w.wardNumber}, ${w.wardName}: ${this.lacks(w).toLowerCase() || 'has enough'}`, geometry: w.geometry! })),
      ...r.places.filter((p) => !k || p.code === k).map((p) => ({ label: `${p.name}${p.approximate ? ' (approximate)' : ''}`, geometry: { type: 'Point', coordinates: [p.longitude, p.latitude] } as unknown as ShapeGeometry })),
    ];
  });

  ngOnInit(): void {
    this.load();
  }

  load(): void {
    this.problem.set('');
    this.api.get<TplWards>('/wards').subscribe({ next: (r) => { this.d.set(r); if (!this.chosen()) this.chosen.set(this.wards()[0]?.wardId || ''); }, error: (e) => this.problem.set(refusalText(e)) });
  }

  missing(code: string): number {
    return this.d()!.wards.reduce((n, w) => n + shortOf(w, code), 0);
  }

  /** A ward chosen on the map comes into sight in the list; one chosen in the list closes when chosen again. */
  choose(id: string, fromMap = true): void {
    this.chosen.set(!fromMap && this.chosen() === id ? '' : id);
    if (fromMap) setTimeout(() => this.host.nativeElement.querySelector(`[data-ward="${id}"]`)?.scrollIntoView({ block: 'nearest' }));
  }

  people(w: TplWard): string {
    return `${w.counted ? '' : 'About '}${w.people.toLocaleString('en-IN')} people${w.perHa === null ? '' : `, ${w.perHa} to a hectare`}`;
  }

  activity(w: TplWard): PjSummaryRow[] {
    return [
      { label: 'Building permits', value: w.permits ? `${w.permits}, ${sqMetres(w.permitSqm)} of floor` : '0' }, { label: 'Floor area used', value: w.farUsed === null ? 'Not known' : `${w.farUsed} times the plot, on average` },
      { label: 'Layouts approved', value: `${w.layouts}` }, { label: 'Land whose use was changed', value: w.changed ? sqMetres(w.changedSqm) : 'None' }, { label: 'Enforcement cases', value: `${w.violations}` },
    ];
  }

  print(): void {
    printArea();
  }

  download(): void {
    const rows = this.d()!.wards.map((w) => ({ ...w, ...Object.fromEntries(w.amenities.flatMap((a) => [[`${a.code}_have`, a.have], [`${a.code}_need`, a.need]])) }));
    downloadCsv('ward-analysis.csv', rows, [{ key: 'wardNumber', label: 'Ward' }, { key: 'wardName', label: 'Name' }, { key: 'people', label: 'People' }, { key: 'areaHa', label: 'Area (hectares)' }, { key: 'perHa', label: 'People to a hectare' },
      ...this.d()!.norms.flatMap((n) => [{ key: `${n.code}_have`, label: n.name }, { key: `${n.code}_need`, label: `${n.name} needed` }]), { key: 'farUsed', label: 'Floor area to plot' }, { key: 'permits', label: 'Building permits' }, { key: 'permitSqm', label: 'Permitted floor (sq m)' }, { key: 'layouts', label: 'Layouts' }, { key: 'changedSqm', label: 'Use changed (sq m)' }, { key: 'violations', label: 'Enforcement cases' }]);
  }
}
