import { Component, computed, inject, input, output, signal } from '@angular/core';
import { TplAnswer } from '../../../core/models/tpl.model';
import { BpmService } from '../../../core/services/bpm.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { TplMapComponent } from '../../town-planning/parts/tpl-map.component';
import { errorText } from '../bpm-utils';

/** What the city's plan fills in for a place; `sure` says which of them were surveyed and so cannot be changed. */
export interface BpmPlaceFacts { lat: number; lng: number; zone?: string; roadWidthM?: number; plotSqm?: number; surveyNo?: string; wardNo?: number; address?: string; sure: { zone: boolean; road: boolean } }

/** From the plan's answer to the form's fields. */
export function factsOfPlace(lat: number, lng: number, a: TplAnswer | null): BpmPlaceFacts {
  const out: BpmPlaceFacts = { lat, lng, sure: { zone: false, road: false } };
  if (!a) return out;
  const loose = a.place.approximate;
  if (a.zone) out.zone = a.zone.code;
  if (a.road?.widthM) out.roadWidthM = a.road.widthM;
  if (a.place.areaSqm && !a.place.isPoint) out.plotSqm = a.place.areaSqm;
  if (a.place.surveyNo || a.place.parcelNo) out.surveyNo = (a.place.surveyNo || a.place.parcelNo)!;
  if (a.place.wardNumber) out.wardNo = a.place.wardNumber;
  if (a.place.address) out.address = a.place.address;
  out.sure = { zone: !!a.zone && !(a.zone as any).approximate && !loose, road: !!a.road?.widthM && !a.road.approximate && !loose };
  return out;
}

/** Where the building will stand: one click on the map, and the city's plan fills in the zone, the road and the plot. */
@Component({
  selector: 'app-bpm-place',
  standalone: true,
  imports: [IconComponent, TplMapComponent],
  template: `
    <app-tpl-map [pick]="true" [plot]="plan()?.plot || here()" [shapes]="plan()?.shapes" label="Map of the city. Click the plot you will build on." height="320px" (picked)="at($event.latitude, $event.longitude)" />
    <p class="bpm-place-say" role="status">
      @if (problem()) { <app-icon name="ri-error-warning-line" [size]="18"></app-icon><span>{{ problem() }}</span> }
      @else if (busy()) { <span>Reading the city's plan…</span> }
      @else if (plan(); as a) { <app-icon name="ri-map-pin-line" [size]="18"></app-icon><span>{{ a.headline }}. {{ filled() }}</span> }
      @else if (chosen()) { <app-icon name="ri-map-pin-line" [size]="18"></app-icon><span>Place marked. Fill in the zone and the road below.</span> }
      @else { <app-icon name="ri-map-pin-line" [size]="18"></app-icon><span>Click your plot on the map. The city's plan then fills in the zone and the road for you.</span> }
    </p>
  `,
  styles: `
    :host { display: block; margin-bottom: var(--pj-space-4); }
    .bpm-place-say { display: flex; gap: var(--pj-space-2); min-height: 24px; margin: var(--pj-space-2) 0 0; font-size: var(--pj-text-small); color: var(--pj-slate); app-icon { flex: none; margin-top: 2px; } }
  `,
})
export class BpmPlaceComponent {
  readonly use = input('');
  readonly facts = output<BpmPlaceFacts>();
  private bpm = inject(BpmService);
  readonly plan = signal<TplAnswer | null>(null);
  readonly chosen = signal<[number, number] | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  private turn = 0;
  readonly here = computed(() => (this.chosen() ? { type: 'Point', coordinates: this.chosen() } : null));
  readonly filled = computed(() => {
    const a = this.plan();
    if (!a) return '';
    const known = [a.zone ? 'the zone' : '', a.road?.widthM ? 'the road' : '', a.place.areaSqm && !a.place.isPoint ? 'the plot area' : ''].filter(Boolean);
    if (!known.length) return 'Fill in the zone and the road below.';
    const what = known.length > 1 ? `${known.slice(0, -1).join(', ')} and ${known[known.length - 1]}` : known[0];
    return `${what[0].toUpperCase()}${what.slice(1)} ${known.length > 1 ? 'are' : 'is'} filled in below${a.approximate ? '; the map is approximate here, so check them' : ''}.`;
  });

  at(lat: number, lng: number): void {
    const turn = ++this.turn;
    this.chosen.set([lng, lat]);
    this.busy.set(true);
    this.problem.set('');
    this.bpm.get<{ known: boolean; plan: TplAnswer | null }>('/place', { lat, lng, use: this.use() }).subscribe({
      next: (r) => {
        if (turn !== this.turn) return;
        this.busy.set(false);
        this.plan.set(r.plan);
        this.facts.emit(factsOfPlace(lat, lng, r.plan));
      },
      error: (e) => {
        if (turn !== this.turn) return;
        this.busy.set(false);
        this.plan.set(null);
        this.problem.set(errorText(e));
        this.facts.emit(factsOfPlace(lat, lng, null));
      },
    });
  }
}
