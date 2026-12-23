import { AfterViewInit, Component, ElementRef, OnDestroy, ViewChild, computed, inject, signal } from '@angular/core';
import * as L from 'leaflet';
import { FncService } from '../../../core/services/fnc.service';
import { PJ_UI } from '../../../shared/ui';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FncApplication, GRADES, GRADE_VAR, dayText, dateTimeText, errorText, gradeText, kindText, rupees, statusText, tokenColour } from '../fnc-utils';

type MapPoint = { appNo: string; name: string; lat: number; lng: number; grade: string; status: string };

const DARK_KEY = 'fnc_map_dark';
// OpenStreetMap tiles; the dark and light looks are CSS filters on the tile layer (fnc.scss), so no map key is needed
const TILES = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
const STAGES = [
  { key: 'all', en: 'All' },
  { key: 'open', en: 'In progress', statuses: ['FEE_DUE', 'SCRUTINY', 'INSPECTION'] },
  { key: 'ISSUED', en: 'NOC issued', statuses: ['ISSUED'] },
  { key: 'REJECTED', en: 'Rejected', statuses: ['REJECTED'] },
];
interface MapData {
  map: MapPoint[];
  hydrants: { id: string; name: string; lat: number; lng: number; status?: 'WORKING' | 'NOT_WORKING' | 'UNKNOWN'; note?: string | null; checkedOn?: string | null; pressureZone?: string | null; sizeMm?: number | null }[];
}

/**
 * The risk map (FNC-N15) on its own page: every building by fire risk grade, the city's hydrants with their 500 m reach,
 * filters by grade and stage, a dark or light base map, and a list of the buildings that flies the map to each one.
 */
@Component({
  selector: 'app-fnc-map',
  standalone: true,
  imports: [...PJ_UI, IconComponent],
  template: `
    @if (failed()) {
      <pj-error-state heading="We could not load the risk map" (retry)="load()" />
    } @else {
      <section class="ptx-home-panel fnc-panel fnc-mapbox fnc-mappage" aria-label="Risk map">
        <div class="fnc-mapbox-head">
          <div>
            <span class="fnc-map-hint">Scroll to zoom · pick a building in the list to fly to it</span>
          </div>
          <div class="fnc-seg" role="group" aria-label="Map style">
            <button type="button" [class.on]="dark()" [attr.aria-pressed]="dark()" (click)="setDark(true)"><app-icon name="ri-moon-line" [size]="16"></app-icon> Dark</button>
            <button type="button" [class.on]="!dark()" [attr.aria-pressed]="!dark()" (click)="setDark(false)"><app-icon name="ri-sun-line" [size]="16"></app-icon> Light</button>
          </div>
        </div>

        <div class="fnc-filters" role="group" aria-label="Filter the map">
          <div class="fnc-filter-row">
            <span class="fnc-filter-label">Risk</span>
            @for (g of grades; track g) {
              <button type="button" class="fnc-chip-btn" [class.on]="shownGrades().has(g)" [attr.aria-pressed]="shownGrades().has(g)" (click)="toggleGrade(g)">
                <i [style.background]="'var(' + gradeVar(g) + ')'"></i>{{ gradeText(g) }}<span class="fnc-chip-n">{{ gradeCount(g) }}</span>
              </button>
            }
          </div>
          <div class="fnc-filter-row">
            <span class="fnc-filter-label">Stage</span>
            @for (st of stages; track st.key) {
              <button type="button" class="fnc-chip-btn" [class.on]="stage() === st.key" [attr.aria-pressed]="stage() === st.key" (click)="setStage(st.key)">{{ st.en }}</button>
            }
            <button type="button" class="fnc-chip-btn fnc-chip-hyd" [class.on]="hydrants()" [attr.aria-pressed]="hydrants()" (click)="toggleHydrants()"><i class="hyd"></i>Hydrants</button>
          </div>
        </div>

        <div class="fnc-mapgrid">
          <div #mapEl class="fnc-map" [class.dark]="dark()" [class.light]="!dark()" role="region" aria-label="Map of buildings by fire risk, with hydrants"></div>
          <aside class="fnc-maplist" aria-label="Buildings on the map">
            <div class="fnc-maplist-head"><strong>{{ visible().length }}</strong> {{ visible().length === 1 ? 'building' : 'buildings' }}</div>
            <ul>
              @for (p of visible(); track p.appNo) {
                <li>
                  <button type="button" [class.active]="selected() === p.appNo" [attr.aria-current]="selected() === p.appNo ? 'true' : null" (click)="focus(p)">
                    <i [style.background]="'var(' + gradeVar(p.grade) + ')'"></i>
                    <span><strong>{{ p.name }}</strong><small>{{ gradeText(p.grade) }} risk · {{ statusText(p.status) }}</small></span>
                    <app-icon class="fnc-ml-chev" [name]="selected() === p.appNo ? 'ri-arrow-up-s-line' : 'ri-arrow-down-s-line'" [size]="18"></app-icon>
                  </button>
                  @if (selected() === p.appNo) {
                    <div class="fnc-ml-detail" role="region" [attr.aria-label]="'Details of ' + p.name">
                      @if (detail(p.appNo); as a) {
                        <!-- outcome first: what was decided, and why -->
                        @if (a.status === 'REJECTED') {
                          <div class="fnc-ml-outcome no"><app-icon name="ri-close-circle-fill" [size]="20"></app-icon>
                            <span><strong>NOC rejected</strong><small>{{ a.decisionRemark || 'No reason recorded.' }}</small></span></div>
                        } @else if (a.status === 'ISSUED') {
                          <div class="fnc-ml-outcome ok"><app-icon name="ri-award-fill" [size]="20"></app-icon>
                            <span><strong>NOC issued{{ a.certificateNo ? ' · ' + a.certificateNo : '' }}</strong>
                              <small>Valid until {{ dayText(a.validUntil) }}{{ a.issuedByName ? ' · by ' + a.issuedByName : '' }}</small></span></div>
                        } @else {
                          <div class="fnc-ml-outcome wait"><app-icon name="ri-time-fill" [size]="20"></app-icon>
                            <span><strong>{{ statusText(a.status) }}</strong>
                              <small>{{ a.inspectionAt ? 'Inspection ' + dateTimeText(a.inspectionAt) + (a.inspectorName ? ' · ' + a.inspectorName : '') : 'Waiting for the next step' }}</small></span></div>
                        }

                        @if (failedChecks(a).length) {
                          <h4 class="fnc-ml-h no">Why it failed</h4>
                          <ul class="fnc-ml-checks">
                            @for (c of failedChecks(a); track c.code) { <li class="no"><app-icon name="ri-close-line" [size]="16"></app-icon>{{ c.en }}</li> }
                          </ul>
                        }

                        <h4 class="fnc-ml-h">Safety checks <span>{{ passedCount(a) }} of {{ a.checklist.length }} passed</span></h4>
                        @if (a.inspectedAt) {
                          <ul class="fnc-ml-checks">
                            @for (c of a.checklist; track c.code) {
                              <li [class.ok]="c.ok === true" [class.no]="c.ok === false">
                                <app-icon [name]="c.ok === true ? 'ri-check-line' : c.ok === false ? 'ri-close-line' : 'ri-subtract-line'" [size]="16"></app-icon>{{ c.en }}
                              </li>
                            }
                          </ul>
                          @if (a.inspectionRemark) { <p class="fnc-ml-note"><app-icon name="ri-chat-quote-line" [size]="16"></app-icon> {{ a.inspectionRemark }}</p> }
                          <p class="fnc-ml-small">Inspected {{ dateTimeText(a.inspectedAt) }}{{ a.inspectorName ? ' by ' + a.inspectorName : '' }}</p>
                        } @else {
                          <p class="fnc-ml-small">Not inspected yet, so no checks have been done.</p>
                        }

                        <h4 class="fnc-ml-h">Why {{ gradeText(a.riskGrade).toLowerCase() }} risk <span>{{ a.riskScore }} points</span></h4>
                        <ul class="fnc-ml-why">
                          @for (w of a.riskReasons; track w.text) { <li><span>{{ w.text }}</span><b>+{{ w.points }}</b></li> }
                        </ul>

                        <dl class="fnc-ml-facts">
                          <div><dt>Application</dt><dd>{{ a.appNo }}</dd></div>
                          <div><dt>Type</dt><dd>{{ kindText(a.kind) }}</dd></div>
                          <div><dt>Use</dt><dd>{{ a.occupancyEn }}</dd></div>
                          <div><dt>Height</dt><dd>{{ a.heightM }} m · {{ a.floors }} {{ a.floors === 1 ? 'floor' : 'floors' }}</dd></div>
                          <div><dt>Built-up</dt><dd>{{ a.builtUpSqm.toLocaleString('en-IN') }} sq m</dd></div>
                          <div><dt>Occupants</dt><dd>{{ a.occupants.toLocaleString('en-IN') }}</dd></div>
                          <div><dt>Fee</dt><dd>{{ rupees(a.fee) }} · {{ a.feePaidAt ? 'paid' : 'not paid' }}</dd></div>
                          <div><dt>Applicant</dt><dd>{{ a.applicantName }}</dd></div>
                        </dl>
                        <p class="fnc-ml-small">{{ a.address }}</p>
                      } @else if (detailError()) {
                        <p class="fnc-ml-small">We could not load the details. <button type="button" class="pj-btn pj-btn-tertiary" (click)="loadDetail(p.appNo)">Try again</button></p>
                      } @else {
                        <p class="fnc-ml-small" aria-live="polite">Loading details…</p>
                      }
                    </div>
                  }
                </li>
              } @empty {
                <li class="fnc-maplist-empty">No buildings match these filters.</li>
              }
            </ul>
          </aside>
        </div>
      </section>
    }
  `,
})
export class FncMapComponent implements AfterViewInit, OnDestroy {
  @ViewChild('mapEl') mapEl?: ElementRef<HTMLDivElement>;
  private fnc = inject(FncService);
  readonly d = signal<MapData | null>(null);
  readonly failed = signal(false);
  readonly grades = GRADES;
  readonly gradeText = gradeText;
  readonly statusText = statusText;
  private map?: L.Map;
  private tiles?: L.TileLayer;
  private buildingLayer?: L.LayerGroup;
  private hydrantLayer?: L.LayerGroup;
  private markers = new Map<string, { m: L.CircleMarker; r: number }>();

  readonly stages = STAGES;
  readonly dark = signal<boolean>(this.storedDark());
  readonly shownGrades = signal<Set<string>>(new Set(GRADES));
  readonly stage = signal('all');
  readonly hydrants = signal(true);
  readonly selected = signal('');
  readonly details = signal<Record<string, FncApplication>>({});
  readonly detailError = signal(false);
  readonly dayText = dayText;
  readonly dateTimeText = dateTimeText;
  readonly kindText = kindText;
  readonly rupees = rupees;
  readonly visible = computed<MapPoint[]>(() => {
    const st = STAGES.find((x) => x.key === this.stage());
    const order = (g: string) => GRADES.length - GRADES.indexOf(g);
    return (this.d()?.map ?? [])
      .filter((p) => this.shownGrades().has(p.grade) && (!st?.statuses || st.statuses.includes(p.status)))
      .sort((a, b) => order(a.grade) - order(b.grade) || a.name.localeCompare(b.name));
  });

  ngAfterViewInit(): void {
    this.load();
  }

  ngOnDestroy(): void {
    this.map?.remove();
  }

  load(): void {
    this.failed.set(false);
    this.fnc.get<MapData>('/dashboard').subscribe({
      next: (d) => {
        this.d.set(d);
        setTimeout(() => this.drawMap(), 0);
      },
      error: (e) => {
        console.warn(errorText(e));
        this.failed.set(true);
      },
    });
  }

  gradeVar(g: string): string {
    return GRADE_VAR[g];
  }

  gradeCount(g: string): number {
    return (this.d()?.map ?? []).filter((p) => p.grade === g).length;
  }

  toggleGrade(g: string): void {
    this.shownGrades.update((set) => {
      const next = new Set(set);
      if (next.has(g)) next.delete(g);
      else next.add(g);
      return next;
    });
    this.applyFilters();
  }

  setStage(key: string): void {
    this.stage.set(key);
    this.applyFilters();
  }

  toggleHydrants(): void {
    this.hydrants.update((v) => !v);
    this.applyFilters();
  }

  setDark(on: boolean): void {
    this.dark.set(on);
    try {
      localStorage.setItem(DARK_KEY, on ? '1' : '0');
    } catch {
      /* storage blocked */
    }
  }

  /** Fly to a building, show its label and mark it in the list. */
  focus(p: MapPoint): void {
    // tapping the open building again closes its details
    if (this.selected() === p.appNo) {
      this.selected.set('');
      return;
    }
    this.selected.set(p.appNo);
    if (!this.details()[p.appNo]) this.loadDetail(p.appNo);
    const hit = this.markers.get(p.appNo);
    if (!this.map || !hit) return;
    this.markers.forEach((x) => x.m.setStyle({ radius: x.r, weight: 2 }));
    hit.m.setStyle({ radius: hit.r + 5, weight: 3 }).bringToFront();
    this.map.flyTo([p.lat, p.lng], Math.max(this.map.getZoom(), 15), { duration: 0.8 });
    this.map.once('moveend', () => hit.m.openTooltip());
  }

  detail(appNo: string): FncApplication | undefined {
    return this.details()[appNo];
  }

  loadDetail(appNo: string): void {
    this.detailError.set(false);
    this.fnc.get<FncApplication>('/applications/' + encodeURIComponent(appNo)).subscribe({
      next: (a) => this.details.update((m) => ({ ...m, [appNo]: a })),
      error: (e) => {
        console.warn(errorText(e));
        this.detailError.set(true);
      },
    });
  }

  failedChecks(a: FncApplication) {
    return a.checklist.filter((c) => c.ok === false);
  }

  passedCount(a: FncApplication): number {
    return a.checklist.filter((c) => c.ok === true).length;
  }

  private applyFilters(): void {
    if (!this.map || !this.buildingLayer || !this.hydrantLayer) return;
    const show = new Set(this.visible().map((p) => p.appNo));
    this.markers.forEach((x, appNo) => {
      const on = this.buildingLayer!.hasLayer(x.m);
      if (show.has(appNo) && !on) this.buildingLayer!.addLayer(x.m);
      if (!show.has(appNo) && on) this.buildingLayer!.removeLayer(x.m);
    });
    if (this.hydrants() && !this.map.hasLayer(this.hydrantLayer)) this.hydrantLayer.addTo(this.map);
    if (!this.hydrants() && this.map.hasLayer(this.hydrantLayer)) this.map.removeLayer(this.hydrantLayer);
    if (this.selected() && !show.has(this.selected())) this.selected.set('');
  }

  private storedDark(): boolean {
    try {
      return localStorage.getItem(DARK_KEY) !== '0';
    } catch {
      return true;
    }
  }

  private drawMap(): void {
    const d = this.d();
    if (!d || !this.mapEl) return;
    this.map?.remove();
    this.markers.clear();
    // canvas renderer: one layer for every marker, so panning and zooming stay smooth
    this.map = L.map(this.mapEl.nativeElement, { center: [17.99, 79.57], zoom: 12, scrollWheelZoom: true, preferCanvas: true, zoomSnap: 0.5, wheelPxPerZoomLevel: 90 });
    this.tiles = L.tileLayer(TILES, { maxZoom: 19, updateWhenIdle: true, keepBuffer: 2, attribution: '&copy; OpenStreetMap contributors' }).addTo(this.map);
    const water = tokenColour('--pj-water');
    const white = tokenColour('--pj-surface') || 'white';
    const tip = (html: string): [string, L.TooltipOptions] => [html, { direction: 'top', offset: [0, -8], className: 'fnc-tip', opacity: 1 }];
    this.hydrantLayer = L.layerGroup();
    for (const h of d.hydrants) {
      // one that does not work covers nobody: hollow and red, with no reach drawn (SRS WTR-FR-034)
      const off = h.status === 'NOT_WORKING';
      const line = tokenColour('--pj-problem-ink');
      if (!off) L.circle([h.lat, h.lng], { radius: 500, color: water, weight: 1, fillColor: water, fillOpacity: 0.1, interactive: false }).addTo(this.hydrantLayer);
      const state = off ? `Not working${h.note ? `: ${h.note}` : ''}` : h.status === 'WORKING' ? `Working${h.checkedOn ? `, checked ${dayText(h.checkedOn)}` : ''}` : 'Not checked yet';
      const more = [h.pressureZone, h.sizeMm ? `${h.sizeMm} mm` : ''].filter(Boolean).join(', ');
      L.circleMarker([h.lat, h.lng], off ? { radius: 5, color: line, weight: 2.5, fillColor: white, fillOpacity: 1 } : { radius: 5, color: white, weight: 1.5, fillColor: water, fillOpacity: 1 })
        .bindTooltip(...tip(`<strong>Hydrant ${this.escape(h.id)}</strong><span>${this.escape(h.name)}</span><span>${this.escape(state)}</span>${more ? `<span>${this.escape(more)}</span>` : ''}`)).addTo(this.hydrantLayer);
    }
    this.buildingLayer = L.layerGroup().addTo(this.map);
    const pts: L.LatLngTuple[] = [];
    for (const p of d.map) {
      const colour = tokenColour(GRADE_VAR[p.grade]);
      const r = p.grade === 'SEVERE' ? 11 : p.grade === 'HIGH' ? 9 : 7;
      const m = L.circleMarker([p.lat, p.lng], { radius: r, color: white, weight: 2, fillColor: colour, fillOpacity: 0.95 })
        .bindTooltip(...tip(`<strong>${this.escape(p.name)}</strong><span><i style="background:${colour}"></i>${gradeText(p.grade)} risk · ${statusText(p.status)}</span>`))
        .on('mouseover', () => this.selected() !== p.appNo && m.setStyle({ radius: r + 4, weight: 3 }).bringToFront())
        .on('mouseout', () => this.selected() !== p.appNo && m.setStyle({ radius: r, weight: 2 }))
        .on('click', () => this.focus(p));
      this.markers.set(p.appNo, { m, r });
      pts.push([p.lat, p.lng]);
    }
    this.applyFilters();
    if (pts.length) this.map.fitBounds(L.latLngBounds(pts).pad(0.15));
  }

  private escape(s: string): string {
    const div = document.createElement('div');
    div.textContent = s;
    return div.innerHTML;
  }
}
