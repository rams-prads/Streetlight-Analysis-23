import { Component, OnInit, computed, inject, input, signal, viewChild } from '@angular/core';
import { RouterLink } from '@angular/router';
import { TrlPlaceAnswer } from '../../../core/models/trl.model';
import { TrlService } from '../../../core/services/trl.service';
import { dateText } from '../../../shared/format/pj-format';
import { MiniMapComponent, SkeletonComponent, TagComponent } from '../../../shared/ui';
import { errorText } from '../trl-utils';

/**
 * "On the map" for a record (GIS phase G1): a small map of where the trade stands, how that position was decided, and a link to
 * the City Map. An officer or inspector can move the pin to where the trade really stands, by clicking the map or with the
 * phone's own position at the place, and take a pin back so the trade stands on its property plot again. The server decides
 * the position by one rule (app/api/v1/trl/places.py), so this card, the City Map and the reports always agree.
 */
@Component({
  selector: 'app-trl-place-card',
  standalone: true,
  imports: [RouterLink, MiniMapComponent, SkeletonComponent, TagComponent],
  template: `
    <section class="trl-card no-print" aria-labelledby="trl-place-h">
      <div class="trl-card-head">
        <h2 id="trl-place-h" class="trl-h">On the map</h2>
        @if (place()?.approximate) { <pj-tag tone="pending">Approximate</pj-tag> }
      </div>
      @if (failed()) {
        <p class="trl-muted">{{ failed() }}</p>
      } @else if (!answer()) {
        <pj-skeleton shape="block" height="220px" />
      } @else {
        <pj-mini-map [lat]="place()?.lat ?? null" [lng]="place()?.lng ?? null" [approximate]="!!place()?.approximate" [picking]="moving()"
          [label]="'Map of where ' + name() + ' stands'" (picked)="pick($event.lng, $event.lat, 'PIN', null)" />
        @if (place(); as p) {
          <p class="trl-sub">{{ how() }}</p>
          @if (p.approximate) {
            <p class="trl-sub">This is only roughly where it is. {{ answer()!.canMove ? 'Move the pin to where the trade really stands.' : 'An officer or inspector can set the real position.' }}</p>
          }
        } @else {
          <p class="trl-muted">No position yet: the ward has no outline on the City Map.</p>
        }
        @if (saved()) { <p class="trl-sub" role="status">{{ saved() }}</p> }
        @if (error()) { <p class="trl-place-error" role="alert">{{ error() }}</p> }

        @if (moving()) {
          <div class="trl-quick">
            <button type="button" class="pj-btn pj-btn-main" [disabled]="!draft() || saving()" (click)="save()">Save this position</button>
            @if (canLocate) {
              <button type="button" class="pj-btn pj-btn-secondary" [disabled]="locating()" (click)="locate()">{{ locating() ? 'Finding you…' : 'Use my location' }}</button>
            }
            <button type="button" class="pj-btn pj-btn-tertiary" (click)="cancel()">Cancel</button>
          </div>
          @if (draft(); as d) {
            <p class="trl-sub">New position {{ d.lat.toFixed(6) }}, {{ d.lng.toFixed(6) }}{{ d.accuracyM ? ', within ' + d.accuracyM + ' m' : '' }}</p>
          }
        } @else {
          <div class="trl-quick">
            <a class="pj-btn pj-btn-secondary" routerLink="/gis" [queryParams]="{ focus: 'licence:' + ref() }">Open in City Map</a>
            @if (answer()!.canMove) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="startMove()">Move the pin</button> }
            @if (answer()!.canForget) {
              <button type="button" class="pj-btn pj-btn-tertiary" [disabled]="saving()" (click)="forget()">Use the property's position</button>
            }
          </div>
        }
      }
    </section>
  `,
  styles: [`.trl-place-error { margin: 0; color: var(--pj-problem-ink); font-size: var(--pj-text-small); }`],
})
export class TrlPlaceCardComponent implements OnInit {
  private trl = inject(TrlService);
  /** ESTABLISHMENT, APPLICATION or SUSPECT */
  readonly kind = input<'ESTABLISHMENT' | 'APPLICATION' | 'SUSPECT'>('ESTABLISHMENT');
  /** The licence, application or place reference number. */
  readonly ref = input.required<string>();
  readonly name = input('the trade');

  readonly answer = signal<TrlPlaceAnswer | null>(null);
  readonly place = computed(() => this.answer()?.place ?? null);
  readonly failed = signal('');
  readonly error = signal('');
  readonly saved = signal('');
  readonly moving = signal(false);
  readonly saving = signal(false);
  readonly locating = signal(false);
  readonly draft = signal<{ lng: number; lat: number; how: 'PIN' | 'GPS'; accuracyM: number | null } | null>(null);
  readonly canLocate = typeof navigator !== 'undefined' && !!navigator.geolocation;
  private readonly map = viewChild(MiniMapComponent);

  /** How the position was decided, in one sentence. */
  readonly how = computed(() => {
    const p = this.place();
    if (!p) return '';
    // a sample position was made by the demo data, not by a person
    const set = p.source !== 'SAMPLE' && p.source !== 'PARCEL';
    const by = set && p.setBy ? ` by ${p.setBy}` : '';
    const on = set && p.setAt ? ` on ${dateText(p.setAt)}` : '';
    const within = p.accuracyM ? `, within ${p.accuracyM} m` : '';
    const upin = p.source === 'PARCEL' && this.answer()?.upin ? ` (${this.answer()!.upin})` : '';
    return `${p.sourceText}${upin}${by}${on}${within}.`;
  });

  ngOnInit(): void {
    this.trl.get<TrlPlaceAnswer>('/map/place', { kind: this.kind(), ref: this.ref() }).subscribe({
      next: (a) => this.answer.set(a),
      error: (e) => this.failed.set(e?.status === 403 ? 'Your role does not show trades on the map.' : errorText(e)),
    });
  }

  startMove(): void {
    this.moving.set(true);
    this.saved.set('');
    this.error.set('');
    this.draft.set(null);
  }

  cancel(): void {
    this.moving.set(false);
    this.draft.set(null);
    this.error.set('');
  }

  pick(lng: number, lat: number, how: 'PIN' | 'GPS', accuracyM: number | null): void {
    this.draft.set({ lng, lat, how, accuracyM });
  }

  /** The phone's own position, for an inspector standing at the trade. */
  locate(): void {
    this.locating.set(true);
    this.error.set('');
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        this.locating.set(false);
        this.pick(pos.coords.longitude, pos.coords.latitude, 'GPS', Math.round(pos.coords.accuracy));
        this.map()?.placeDraft(pos.coords.longitude, pos.coords.latitude);
      },
      () => {
        this.locating.set(false);
        this.error.set('Your location could not be read. Allow location for this site, or click the map instead.');
      },
      { enableHighAccuracy: true, timeout: 15000 },
    );
  }

  save(): void {
    const d = this.draft();
    if (!d) return;
    this.saving.set(true);
    this.error.set('');
    this.trl.put<TrlPlaceAnswer>('/map/place', { kind: this.kind(), ref: this.ref(), lat: d.lat, lng: d.lng, how: d.how, accuracyM: d.accuracyM }).subscribe({
      next: (a) => {
        this.saving.set(false);
        this.answer.set(a);
        this.moving.set(false);
        this.draft.set(null);
        this.saved.set('Position saved. The City Map now shows the trade here.');
      },
      error: (e) => {
        this.saving.set(false);
        this.error.set(errorText(e));
      },
    });
  }

  forget(): void {
    this.saving.set(true);
    this.error.set('');
    this.trl.remove<TrlPlaceAnswer>(`/map/place?kind=${this.kind()}&ref=${encodeURIComponent(this.ref())}`).subscribe({
      next: (a) => {
        this.saving.set(false);
        this.answer.set(a);
        this.saved.set(a.place?.source === 'PARCEL' ? 'The trade stands on its property plot again.' : 'The pin is taken back.');
      },
      error: (e) => {
        this.saving.set(false);
        this.error.set(errorText(e));
      },
    });
  }
}
