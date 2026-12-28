import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { TplAnswer } from '../../../core/models/tpl.model';
import { BpmService } from '../../../core/services/bpm.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { TplMapComponent } from '../../town-planning/parts/tpl-map.component';
import { TplSearchComponent } from '../../town-planning/parts/tpl-search.component';
import { BpmLargest, BpmPlace } from '../bpm-drawing';
import { errorText, rupees, sqm } from '../bpm-utils';

/** What the city's plan fills in for a place; `sure` says which of them were surveyed and so cannot be changed. */
export interface BpmPlaceFacts { lat: number; lng: number; zone?: string; roadWidthM?: number; plotSqm?: number; surveyNo?: string; wardNo?: number; address?: string; landNo?: string; sure: { zone: boolean; road: boolean } }

/** From the plan's answer to the form's fields. */
export function factsOfPlace(lat: number, lng: number, a: TplAnswer | null): BpmPlaceFacts {
  const out: BpmPlaceFacts = { lat, lng, sure: { zone: false, road: false } };
  if (!a) return out;
  const loose = a.place.approximate;
  if (a.zone) out.zone = a.zone.code;
  if (a.road?.widthM) out.roadWidthM = a.road.widthM;
  if (a.place.areaSqm && !a.place.isPoint) out.plotSqm = a.place.areaSqm;
  if (a.place.surveyNo || a.place.parcelNo) out.surveyNo = (a.place.surveyNo || a.place.parcelNo)!;
  if (a.place.upin || a.place.parcelNo) out.landNo = (a.place.upin || a.place.parcelNo)!;
  if (a.place.wardNumber) out.wardNo = a.place.wardNumber;
  if (a.place.address) out.address = a.place.address;
  out.sure = { zone: !!a.zone && !(a.zone as any).approximate && !loose, road: !!a.road?.widthM && !a.road.approximate && !loose };
  return out;
}

/** Where the building will stand: found by its number or with one click on the map, and the city's plan fills in the zone, the road and the plot. */
@Component({
  selector: 'app-bpm-place',
  standalone: true,
  imports: [IconComponent, TplMapComponent, TplSearchComponent],
  template: `
    <div class="tpl"><app-tpl-search (chosen)="find($event.number)" /></div>
    <app-tpl-map [pick]="true" [browse]="browse()" [plot]="plan()?.plot || here()" [shapes]="plan()?.shapes" label="Map of the city. Click the plot you will build on." [height]="height()" (picked)="at($event.latitude, $event.longitude)" />
    @if (say()) {
      <p class="bpm-place-say" role="status">
        @if (problem()) { <app-icon name="ri-error-warning-line" [size]="18"></app-icon><span>{{ problem() }}</span> }
        @else if (busy() && !plan()) { <span>Reading the city's plan…</span> }
        @else if (plan(); as a) { <app-icon name="ri-map-pin-line" [size]="18"></app-icon><span>{{ a.headline }}. {{ filled() }}</span> }
        @else if (chosen()) { <app-icon name="ri-map-pin-line" [size]="18"></app-icon><span>Place marked. Fill in the zone and the road below.</span> }
        @else { <app-icon name="ri-map-pin-line" [size]="18"></app-icon><span>Search by property, land or survey number, or click your plot on the map. The city's plan then fills in the zone and the road for you.</span> }
      </p>
      @if (offer() && answer()?.largest; as l) {
        <div class="bpm-largest"><p><b>The largest {{ useText() }} the rules allow here</b> is about {{ l.floors }} {{ l.floors === 1 ? 'floor' : 'floors' }}, {{ l.heightM }} m tall, with {{ size(l.builtUpSqm) }} built up. Fees would be about {{ money(l.fee) }}{{ l.outsideLayout ? ', and ' + money(l.outsideLayout) + ' more outside an approved layout' : '' }}.</p>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="largest.emit(l)">Start from these sizes</button></div>
      }
    }
  `,
  styles: `
    :host { display: grid; gap: var(--pj-space-3); margin-bottom: var(--pj-space-4); min-width: 0; }
    .bpm-place-say { display: flex; gap: var(--pj-space-2); min-height: 24px; margin: 0; font-size: var(--pj-text-small); color: var(--pj-slate); app-icon { flex: none; margin-top: 2px; } }
    .bpm-largest { display: flex; flex-wrap: wrap; gap: var(--pj-space-3); align-items: center; padding: var(--pj-space-3) var(--pj-space-4); border-radius: var(--pj-radius-md); background: var(--pj-canvas); p { flex: 1 1 18rem; margin: 0; } .pj-btn { flex: none; } }
  `,
})
export class BpmPlaceComponent {
  readonly use = input('');
  readonly useName = input('');
  /** The plot's size, where the person gave one. */
  readonly plotSqm = input<number | null>(null);
  readonly height = input('320px');
  readonly browse = input(false);
  /** Says under the map what was found; a page with its own answer beside the map leaves it out. */
  readonly say = input(true);
  /** Offers the largest building's sizes for the form. */
  readonly offer = input(true);
  readonly facts = output<BpmPlaceFacts>();
  readonly found = output<BpmPlace | null>();
  readonly largest = output<BpmLargest>();
  private bpm = inject(BpmService);
  readonly answer = signal<BpmPlace | null>(null);
  readonly plan = computed(() => this.answer()?.plan ?? null);
  readonly chosen = signal<[number, number] | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly size = sqm;
  readonly money = rupees;
  readonly useText = computed(() => this.useName().toLowerCase() || 'building');
  private turn = 0;
  private asked: { lat?: number; lng?: number; number?: string } | null = null;
  readonly here = computed(() => (this.chosen() ? { type: 'Point' as const, coordinates: this.chosen()! } : null));
  readonly filled = computed(() => {
    const a = this.plan();
    if (!a) return '';
    const known = [a.zone ? 'the zone' : '', a.road?.widthM ? 'the road' : '', a.place.areaSqm && !a.place.isPoint ? 'the plot area' : ''].filter(Boolean);
    if (!known.length) return 'Fill in the zone and the road below.';
    const what = known.length > 1 ? `${known.slice(0, -1).join(', ')} and ${known[known.length - 1]}` : known[0];
    return `${what[0].toUpperCase()}${what.slice(1)} ${known.length > 1 ? 'are' : 'is'} filled in below${a.approximate ? '; the map is approximate here, so check them' : ''}.`;
  });

  constructor() {
    // another kind of building, or another size of plot: the same place is asked about again, without touching the form
    effect(() => {
      this.use();
      this.plotSqm();
      untracked(() => { if (this.asked) this.read(this.asked, false); });
    });
  }

  at(lat: number, lng: number): void {
    this.chosen.set([lng, lat]);
    this.read({ lat, lng }, true);
  }

  find(number: string): void {
    this.read({ number }, true);
  }

  private read(where: { lat?: number; lng?: number; number?: string }, fresh: boolean): void {
    const turn = ++this.turn;
    this.asked = where;
    this.busy.set(true);
    this.problem.set('');
    this.bpm.get<BpmPlace>('/place', { ...where, use: this.use(), plotSqm: this.plotSqm() }).subscribe({
      next: (r) => {
        if (turn !== this.turn) return;
        this.busy.set(false);
        const lat = r.plan?.place.latitude ?? where.lat, lng = r.plan?.place.longitude ?? where.lng;
        if (lat == null || lng == null) { this.problem.set('This number is not on the map. Click the plot on the map instead.'); this.found.emit(null); return; }
        // a click keeps its own place: the plan may answer with the middle of the plot
        if (where.lat == null) this.chosen.set([lng, lat]);
        this.answer.set(r);
        this.found.emit(r);
        if (fresh) this.facts.emit(factsOfPlace(where.lat ?? lat, where.lng ?? lng, r.plan));
      },
      error: (e) => {
        if (turn !== this.turn) return;
        this.busy.set(false);
        this.answer.set(null);
        this.found.emit(null);
        this.problem.set(errorText(e));
        if (fresh && where.lat != null) this.facts.emit(factsOfPlace(where.lat, where.lng!, null));
      },
    });
  }
}
