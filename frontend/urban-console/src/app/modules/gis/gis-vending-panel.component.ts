import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { Router } from '@angular/router';
import { GisDrawShape, GisMapZone } from '../../core/models/gis.model';
import { TrlVendHere } from '../../core/models/trl.model';
import { TrlService } from '../../core/services/trl.service';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { PjPage } from '../../shared/ui/register';
import { GisI18nService } from './gis-i18n';

type Mode = 'here' | 'mark';
type Task = 'outline' | 'spots' | 'spot' | 'unit' | null;

/**
 * Street vending on the City Map (GIS phase G4). In the street: the zone and its rules where the officer stands, and a
 * vendor's own spot. For the committee's secretary: a zone's outline drawn corner by corner, its spots laid out along a line,
 * one spot moved, or outlines and spots loaded from the city's survey.
 */
@Component({
  selector: 'app-gis-vending-panel',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="gis-panel-head">
      <h2>{{ i18n.t('vending') }}</h2>
      <p class="gis-muted">{{ i18n.t(mode() === 'here' ? 'vendingHereHint' : 'vendingMarkHint') }}</p>
    </div>
    <div class="gis-panel-body">
      @if (canAsk() && canMark()) {
        <div class="gis-seg" role="group" [attr.aria-label]="i18n.t('vending')">
          <button type="button" [attr.aria-pressed]="mode() === 'here'" (click)="setMode('here')"><app-icon name="ri-map-pin-user-line" [size]="16"></app-icon>{{ i18n.t('appliesHere') }}</button>
          <button type="button" [attr.aria-pressed]="mode() === 'mark'" (click)="setMode('mark')"><app-icon name="ri-shape-line" [size]="16"></app-icon>{{ i18n.t('markZones') }}</button>
        </div>
      }

      @if (mode() === 'here') {
        <label class="gis-input gis-near-search"><span class="pj-sr-only">{{ i18n.t('vendorNo') }}</span>
          <input type="text" [value]="vendor()" (input)="vendor.set($any($event.target).value)" [placeholder]="i18n.t('vendorNo')" autocomplete="off" /></label>
        <div class="gis-drive-row">
          <button type="button" class="gis-btn solid" [disabled]="busy()" (click)="fromPhone()"><app-icon name="ri-focus-3-line" [size]="18"></app-icon>{{ i18n.t('useLocation') }}</button>
          <button type="button" class="gis-btn" [disabled]="busy()" (click)="fromMiddle()">{{ i18n.t('mapMiddle') }}</button>
        </div>
        @if (here(); as h) {
          @if (h.zone; as z) {
            <div [class]="'gis-tile wide ' + (z.inside && z.kind === 'NONE' ? 'bad' : z.inside ? 'ok' : 'quiet')">
              <span class="gis-tile-label"><app-icon name="ri-store-3-line" [size]="15"></app-icon>{{ z.code }} · {{ z.kindText }}</span>
              <b class="gis-tile-value">{{ z.name }}</b>
              <span class="gis-tile-sub">{{ z.hours }}</span>
              @if (z.kind !== 'NONE') { <span class="gis-tile-sub">{{ i18n.t('spotsHeld', { h: z.held, n: z.spots }) }}</span> }
            </div>
          }
          <ul class="gis-notes" aria-live="polite">@for (n of h.notes; track n) { <li>{{ n }}</li> }</ul>
          @if (canAsk()) { <button type="button" class="gis-btn solid wide" (click)="record()">{{ i18n.t('recordAction') }}</button> }
        }
      } @else {
        <label class="gis-input gis-near-search"><span class="pj-sr-only">{{ i18n.t('zoneWord') }}</span>
          <select (change)="choose($any($event.target).value)">
            <option value="">{{ i18n.t('chooseZone') }}</option>
            @for (z of zones(); track z.code) { <option [value]="z.code" [selected]="code() === z.code">{{ z.code }} · {{ z.name }}</option> }
          </select></label>
        @if (zone(); as z) {
          <p class="gis-note-inline">{{ z.kindText }} · {{ outlineText(z) }}</p>
          @if (z.spots) { <p class="gis-note-inline">{{ i18n.t('spotsPlaced', { p: z.placed, n: z.spots }) }}</p> }
          @if (!task() || task() === 'unit') {
            <div class="gis-tasks">
              <button type="button" class="gis-btn" (click)="start('outline')">{{ i18n.t(z.shape ? 'redrawOutline' : 'drawOutline') }}</button>
              @if (z.spots) {
                <button type="button" class="gis-btn" (click)="start('spots')">{{ i18n.t('layOutSpots', { n: z.spots }) }}</button>
                <div class="gis-drive-row">
                  <label class="gis-input gis-spot-no"><span class="pj-sr-only">{{ i18n.t('spotNo') }}</span>
                    <input type="number" min="1" [max]="z.spots" [value]="spotNo()" (input)="spotNo.set(+$any($event.target).value)" /></label>
                  <button type="button" class="gis-btn" [disabled]="spotNo() < 1 || spotNo() > z.spots" (click)="start('spot')">{{ i18n.t('moveSpot') }}</button>
                </div>
              }
            </div>
          } @else {
            <p class="gis-note-inline" aria-live="polite">{{ taskHint() }}</p>
            <div class="gis-drive-row">
              <button type="button" class="gis-btn solid" [disabled]="busy() || !ready()" (click)="save(z)">{{ i18n.t('save') }}</button>
              @if (task() !== 'spot') { <button type="button" class="gis-text-btn" [disabled]="!points().length" (click)="undo.emit()">{{ i18n.t('undoCorner') }}</button> }
              <button type="button" class="gis-text-btn" (click)="stop()">{{ i18n.t('cancel') }}</button>
            </div>
          }
        }
        @if (units().length) {
          <div class="gis-tasks">
            <label class="gis-input"><span class="pj-sr-only">{{ i18n.t('unitWord') }}</span>
              <select (change)="chooseUnit($any($event.target).value)">
                <option value="">{{ i18n.t('chooseUnit') }}</option>
                @for (u of units(); track u.licenceNo) { <option [value]="u.licenceNo" [selected]="unit() === u.licenceNo">{{ u.name }}</option> }
              </select></label>
            @if (unit() && task() !== 'unit') { <button type="button" class="gis-btn" (click)="start('unit')">{{ i18n.t('setUnitPlace') }}</button> }
            @if (task() === 'unit') {
              <p class="gis-note-inline" aria-live="polite">{{ i18n.t(points().length ? 'unitPicked' : 'unitHint') }}</p>
              <div class="gis-drive-row">
                <button type="button" class="gis-btn solid" [disabled]="busy() || !points().length" (click)="saveUnit()">{{ i18n.t('save') }}</button>
                <button type="button" class="gis-text-btn" (click)="stop()">{{ i18n.t('cancel') }}</button>
              </div>
            }
          </div>
        }
        <label class="gis-btn gis-import">
          <app-icon name="ri-upload-2-line" [size]="18"></app-icon>{{ i18n.t('importZones') }}
          <input type="file" accept=".geojson,.json,application/geo+json,application/json" (change)="importFile($event)" />
        </label>
        <p class="gis-note-inline">{{ i18n.t('importHint') }}</p>
      }
      @if (done()) { <div class="gis-drive-done" role="status"><app-icon name="ri-checkbox-circle-line" [size]="22"></app-icon><p>{{ done() }}</p></div> }
      @if (problem()) { <p class="gis-drive-problem" role="alert">{{ problem() }}</p> }
    </div>
  `,
})
export class GisVendingPanelComponent implements OnInit {
  i18n = inject(GisI18nService);
  private trl = inject(TrlService);
  private router = inject(Router);
  readonly canAsk = input(false);
  readonly canMark = input(false);
  /** A zone the map was opened on. */
  readonly initial = input('');
  /** The corners, line or point clicked on the map so far. */
  readonly points = input<[number, number][]>([]);
  /** The middle of the map, asked when the officer chooses it. */
  readonly centre = input.required<() => [number, number] | null>();
  readonly draw = output<GisDrawShape | null>();
  readonly undo = output<void>();
  readonly located = output<[number, number]>();
  /** A zone chosen, to be shown; and a change to its outline or spots, to be redrawn. */
  readonly show = output<GisMapZone>();
  readonly changed = output<void>();
  /** A food truck is being placed: show the others. */
  readonly showUnits = output<void>();

  readonly mode = signal<Mode>('here');
  readonly zones = signal<GisMapZone[]>([]);
  readonly code = signal('');
  readonly task = signal<Task>(null);
  readonly spotNo = signal(1);
  /** Food trucks and night markets, to set where each stands. */
  readonly units = signal<{ licenceNo: string; name: string }[]>([]);
  readonly unit = signal('');
  readonly vendor = signal('');
  readonly here = signal<TrlVendHere | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly done = signal('');
  private at: [number, number] | null = null;

  readonly zone = computed(() => this.zones().find((z) => z.code === this.code()) ?? null);
  readonly ready = computed(() => this.points().length >= (this.task() === 'outline' ? 3 : this.task() === 'spots' ? 2 : 1));
  readonly taskHint = computed(() => {
    const n = this.points().length;
    if (this.task() === 'outline') return this.i18n.t(n < 3 ? 'drawHint' : 'drawMore', { n });
    if (this.task() === 'spots') return this.i18n.t('lineHint', { n });
    return this.i18n.t(n ? 'spotPicked' : 'spotHint', { n: this.spotNo() });
  });

  ngOnInit(): void {
    this.mode.set(this.canMark() && (this.initial() || !this.canAsk()) ? 'mark' : 'here');
    this.code.set(this.initial());
    if (this.canMark()) {
      this.load();
      this.trl.get<PjPage<{ licenceNo: string; name: string }>>('/vending/units', { limit: 100 }).subscribe({ next: (p) => this.units.set(p.items) });
    }
  }

  chooseUnit(licenceNo: string): void {
    this.stop();
    this.done.set('');
    this.unit.set(licenceNo);
  }

  saveUnit(): void {
    const at = this.points()[0];
    if (!at) return;
    this.busy.set(true);
    this.problem.set('');
    this.trl.put<{ message: string }>(`/vending/map/units/${encodeURIComponent(this.unit())}`, { longitude: at[0], latitude: at[1] }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.stop();
        this.done.set(r.message);
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.fail(e);
      },
    });
  }

  load(): void {
    this.trl.get<PjPage<GisMapZone>>('/vending/map/zones', { limit: 100 }).subscribe({
      next: (p) => this.zones.set(p.items),
      error: (e) => this.fail(e),
    });
  }

  setMode(m: Mode): void {
    this.stop();
    this.problem.set('');
    this.done.set('');
    this.mode.set(m);
  }

  choose(code: string): void {
    this.stop();
    this.done.set('');
    this.problem.set('');
    this.code.set(code);
    this.spotNo.set(1);
    const z = this.zone();
    if (z) this.show.emit(z);
  }

  start(task: Exclude<Task, null>): void {
    this.problem.set('');
    this.done.set('');
    this.task.set(task);
    this.draw.emit(task === 'outline' ? 'area' : task === 'spots' ? 'line' : 'point');
    if (task === 'unit') this.showUnits.emit();
  }

  stop(): void {
    this.task.set(null);
    this.draw.emit(null);
  }

  save(z: GisMapZone): void {
    const points = this.points();
    const base = `/vending/map/zones/${encodeURIComponent(z.code)}`;
    const request = this.task() === 'outline' ? this.trl.put<{ message: string }>(`${base}/shape`, { ring: points })
      : this.task() === 'spots' ? this.trl.put<{ message: string }>(`${base}/spots`, { line: points })
        : this.trl.put<{ message: string }>(`${base}/spots/${this.spotNo()}`, { longitude: points[0][0], latitude: points[0][1] });
    this.busy.set(true);
    this.problem.set('');
    request.subscribe({
      next: (r) => {
        this.busy.set(false);
        this.stop();
        this.done.set(r.message);
        this.load();
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.fail(e);
      },
    });
  }

  async importFile(event: Event): Promise<void> {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    this.problem.set('');
    this.done.set('');
    let features: unknown;
    try {
      features = JSON.parse(await file.text())?.features;
    } catch {
      features = null;
    }
    if (!Array.isArray(features) || !features.length) return this.problem.set(this.i18n.t('notGeoJson'));
    this.busy.set(true);
    this.trl.post<{ message: string; skipped: string[] }>('/vending/map/import', { features }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.done.set([r.message, ...r.skipped.slice(0, 3)].join(' '));
        this.load();
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.fail(e);
      },
    });
  }

  fromPhone(): void {
    this.problem.set('');
    if (!navigator.geolocation) return this.problem.set(this.i18n.t('noPosition'));
    this.busy.set(true);
    navigator.geolocation.getCurrentPosition(
      (p) => this.ask([p.coords.longitude, p.coords.latitude]),
      () => {
        this.busy.set(false);
        this.problem.set(this.i18n.t('noPosition'));
      },
      { enableHighAccuracy: true, timeout: 15000 },
    );
  }

  fromMiddle(): void {
    const c = this.centre()();
    if (c) this.ask(c);
  }

  private ask(at: [number, number]): void {
    this.at = at;
    this.busy.set(true);
    this.problem.set('');
    this.located.emit(at);
    this.trl.get<TrlVendHere>('/vending/here', { lng: at[0], lat: at[1], vendor: this.vendor().trim() }).subscribe({
      next: (h) => {
        this.busy.set(false);
        this.here.set(h);
      },
      error: (e) => {
        this.busy.set(false);
        this.here.set(null);
        this.fail(e);
      },
    });
  }

  /** Opens the enforcement record with this place and vendor filled in. */
  record(): void {
    if (!this.at) return;
    this.router.navigate(['/modules/trl', 'vending'], { queryParams: { record: 1, lng: this.at[0], lat: this.at[1], vendor: this.vendor().trim() || null } });
  }

  outlineText(z: GisMapZone): string {
    if (!z.shape) return this.i18n.t('noOutline');
    return this.i18n.t(z.shape.approximate ? 'sampleOutline' : z.shape.source === 'IMPORTED' ? 'importedOutline' : 'drawnOutline');
  }

  private fail(e: any): void {
    this.problem.set(typeof e?.error?.detail === 'string' ? e.error.detail : this.i18n.t('tryAgain'));
  }
}
