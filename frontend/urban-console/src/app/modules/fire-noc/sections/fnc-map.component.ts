import { AfterViewInit, Component, ElementRef, OnDestroy, ViewChild, computed, inject, output, signal } from '@angular/core';
import * as L from 'leaflet';
import { FncService } from '../../../core/services/fnc.service';
import { plural } from '../../../shared/format/pj-format';
import { PJ_UI } from '../../../shared/ui';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FncBuildingRow, FncHydrant, FncStation, NOC, WATER, buildingTag, farText } from '../fnc-safety';
import { GRADES, GRADE_VAR, dayText, errorText, gradeText, tokenColour } from '../fnc-utils';

/** A building as the brigade sees it: its risk, and how soon an engine and water can be there. */
export interface FncMapBuilding extends Pick<FncBuildingRow, 'buildingNo' | 'name' | 'address' | 'latitude' | 'longitude' | 'occupancyEn' | 'heightM' | 'occupants' | 'grade' | 'score' | 'state' | 'noc' | 'openFindings'> {
  roadName: string | null; roadWidthM: number | null; roadApprox: boolean;
  station: string | null; stationM: number | null; minutes: number | null; timely: 'GOOD' | 'SLOW' | 'LATE' | null; engineRoad: boolean | null;
  hydrant: string | null; hydrantM: number | null; hydrantNear: boolean | null; hydrantState?: FncHydrant['state']; waterProblem: string | null;
}
interface MapData {
  buildings: FncMapBuilding[]; stations: FncStation[]; hydrants: (FncHydrant & { lat: number; lng: number })[];
  trades: { name: string; licenceNo: string; kind: string; lat: number; lng: number }[]; places: { name: string; kind: string; lat: number; lng: number }[]; fires: { fireNo: string; place: string; at: string; lat: number; lng: number; buildingNo: string | null }[];
  response: { goodMinutes: number; lateMinutes: number; engineRoadM: number; hydrantReachM: number };
}

const DARK_KEY = 'fnc_map_dark';
// OpenStreetMap tiles; the dark and light looks are CSS filters on the tile layer (fnc.scss), so no map key is needed
const TILES = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
const SHOW = [
  { key: 'all', en: 'All', fits: () => true },
  { key: 'noc', en: 'No NOC in force', fits: (b: FncMapBuilding) => !['VALID', 'NOT_NEEDED'].includes(b.noc) },
  { key: 'missing', en: 'Measures missing', fits: (b: FncMapBuilding) => b.openFindings > 0 },
  { key: 'action', en: 'Action taken', fits: (b: FncMapBuilding) => b.state === 'UNSAFE' || b.state === 'SEALED' },
  { key: 'slow', en: 'Hard to reach', fits: (b: FncMapBuilding) => b.timely === 'LATE' || b.engineRoad === false || b.hydrantNear === false },
];
const LAYERS = [
  { key: 'hydrants', en: 'Hydrants', token: '--pj-water' }, { key: 'stations', en: 'Fire stations', token: '--pj-navy' }, { key: 'places', en: 'Hospitals and schools', token: '--pj-teal-ink' },
  { key: 'trades', en: 'Hazardous trades', token: '--pj-pending-ink' }, { key: 'fires', en: 'Past fires', token: '--pj-problem-ink' },
];
const REACH: Record<string, [string, string]> = { GOOD: ['In good time', '--pj-done-ink'], SLOW: ['Slow', '--pj-pending-ink'], LATE: ['Too late', '--pj-problem-ink'] };

/** What stands in the way of the fire brigade at one building, worst first. */
export function hurdles(b: FncMapBuilding, response: MapData['response']): string[] {
  return [
    ...(b.timely === 'LATE' ? [`An engine needs about ${b.minutes} minutes`] : []),
    ...(b.engineRoad === false ? [`The road is ${b.roadApprox ? 'about ' : ''}${b.roadWidthM} m wide; an engine needs ${response.engineRoadM} m`] : []),
    ...(b.hydrantNear === false ? [`The nearest working hydrant is ${farText(b.hydrantM!)} away`] : []),
    ...(b.hydrantNear && b.hydrantState === 'WEAK' ? ['The nearest hydrant has weak pressure'] : []), ...(b.waterProblem ? [b.waterProblem] : []),
  ];
}

/**
 * The risk map on its own page: every building by fire risk or by how soon an engine is there, with hydrants, stations, hospitals and schools, hazardous trades and
 * past fires to switch on, a dark or light base map, and a list of the buildings that flies the map to each one.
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
          <div class="fnc-seg" role="group" aria-label="Colour the buildings by">
            <button type="button" [class.on]="by() === 'risk'" [attr.aria-pressed]="by() === 'risk'" (click)="colourBy('risk')"><app-icon name="ri-fire-line" [size]="16"></app-icon> Fire risk</button>
            <button type="button" [class.on]="by() === 'reach'" [attr.aria-pressed]="by() === 'reach'" (click)="colourBy('reach')"><app-icon name="ri-truck-line" [size]="16"></app-icon> Time to reach</button>
          </div>
          <div class="fnc-seg" role="group" aria-label="Map style">
            <button type="button" [class.on]="dark()" [attr.aria-pressed]="dark()" (click)="setDark(true)"><app-icon name="ri-moon-line" [size]="16"></app-icon> Dark</button>
            <button type="button" [class.on]="!dark()" [attr.aria-pressed]="!dark()" (click)="setDark(false)"><app-icon name="ri-sun-line" [size]="16"></app-icon> Light</button>
          </div>
        </div>

        <div class="fnc-filters" role="group" aria-label="Filter the map">
          <div class="fnc-filter-row">
            @if (by() === 'risk') {
              <span class="fnc-filter-label">Risk</span>
              @for (g of grades; track g) {
                <button type="button" class="fnc-chip-btn" [class.on]="shownGrades().has(g)" [attr.aria-pressed]="shownGrades().has(g)" (click)="toggleGrade(g)"><i [style.background]="'var(' + gradeVar(g) + ')'"></i>{{ gradeText(g) }}<span class="fnc-chip-n">{{ gradeCount(g) }}</span></button>
              }
            } @else {
              <span class="fnc-filter-label">Engine</span>
              @for (k of reachKeys; track k) { <span class="fnc-chip-key"><i [style.background]="'var(' + reach[k][1] + ')'"></i>{{ reachText(k) }}<span class="fnc-chip-n">{{ reachCount(k) }}</span></span> }
            }
          </div>
          <div class="fnc-filter-row">
            <span class="fnc-filter-label">Show</span>
            @for (s of show; track s.key) { <button type="button" class="fnc-chip-btn" [class.on]="only() === s.key" [attr.aria-pressed]="only() === s.key" (click)="setOnly(s.key)">{{ s.en }}</button> }
          </div>
          <div class="fnc-filter-row">
            <span class="fnc-filter-label">Also</span>
            @for (l of layers; track l.key) { <button type="button" class="fnc-chip-btn" [class.on]="on().has(l.key)" [attr.aria-pressed]="on().has(l.key)" (click)="toggleLayer(l.key)"><i [style.background]="'var(' + l.token + ')'"></i>{{ l.en }}</button> }
          </div>
        </div>

        <div class="fnc-mapgrid">
          <div #mapEl class="fnc-map" [class.dark]="dark()" [class.light]="!dark()" role="region" aria-label="Map of buildings by fire risk"></div>
          <aside class="fnc-maplist" aria-label="Buildings on the map">
            <div class="fnc-maplist-head"><strong>{{ visible().length }}</strong> {{ visible().length === 1 ? 'building' : 'buildings' }}</div>
            <ul>
              @for (b of visible(); track b.buildingNo) {
                <li>
                  <button type="button" [class.active]="selected() === b.buildingNo" [attr.aria-expanded]="selected() === b.buildingNo" (click)="focus(b)">
                    <i [style.background]="'var(' + colourOf(b) + ')'"></i>
                    <span><strong>{{ b.name }}</strong><small>{{ by() === 'risk' ? gradeText(b.grade) + ' risk. ' + tag(b).text : b.minutes === null ? 'Not known' : 'About ' + b.minutes + ' minutes' }}</small></span>
                    <app-icon class="fnc-ml-chev" [name]="selected() === b.buildingNo ? 'ri-arrow-up-s-line' : 'ri-arrow-down-s-line'" [size]="18"></app-icon>
                  </button>
                  @if (selected() === b.buildingNo) {
                    <div class="fnc-ml-detail" role="region" [attr.aria-label]="'Details of ' + b.name">
                      <pj-tag [tone]="tag(b).tone">{{ tag(b).text }}</pj-tag>
                      @if (inTheWay(b).length) { <h4 class="fnc-ml-h no">In the way of the fire brigade</h4><ul class="fnc-ml-checks">@for (h of inTheWay(b); track h) { <li class="no"><app-icon name="ri-alert-line" [size]="16"></app-icon>{{ h }}</li> }</ul> }
                      <dl class="fnc-ml-facts">
                        <div><dt>Nearest station</dt><dd>{{ b.station ? b.station + ', ' + far(b.stationM!) : 'None recorded' }}</dd></div>
                        <div><dt>Time to reach</dt><dd>{{ b.minutes === null ? 'Not known' : 'About ' + b.minutes + ' minutes' }}</dd></div>
                        <div><dt>Nearest hydrant</dt><dd>{{ b.hydrant ? far(b.hydrantM!) + (b.hydrantState ? ', ' + water[b.hydrantState].text.toLowerCase() : '') : 'None working' }}</dd></div>
                        <div><dt>Road</dt><dd>{{ b.roadWidthM === null ? 'Not known' : (b.roadApprox ? 'About ' : '') + b.roadWidthM + ' m wide' }}</dd></div>
                        <div><dt>Fire NOC</dt><dd>{{ noc[b.noc].text }}</dd></div>
                        <div><dt>Used as</dt><dd>{{ b.occupancyEn }}</dd></div>
                        <div><dt>Size</dt><dd>{{ b.heightM }} m, up to {{ b.occupants.toLocaleString('en-IN') }} people</dd></div>
                        @if (b.openFindings) { <div><dt>Missing</dt><dd>{{ count(b.openFindings, 'measure') }}</dd></div> }
                      </dl>
                      <p class="fnc-ml-small">{{ b.address }}</p>
                      <button type="button" class="pj-btn pj-btn-secondary" (click)="navigate.emit('building/' + b.buildingNo)">Open the building</button>
                    </div>
                  }
                </li>
              } @empty { <li class="fnc-maplist-empty">{{ d() ? 'No buildings match these filters.' : 'Loading the buildings…' }}</li> }
            </ul>
          </aside>
        </div>
      </section>
    }
  `,
})
export class FncMapComponent implements AfterViewInit, OnDestroy {
  @ViewChild('mapEl') mapEl?: ElementRef<HTMLDivElement>;
  readonly navigate = output<string>();
  private fnc = inject(FncService);
  readonly d = signal<MapData | null>(null);
  readonly failed = signal(false);
  readonly grades = GRADES;
  readonly show = SHOW;
  readonly layers = LAYERS;
  readonly reach = REACH;
  readonly reachKeys = ['GOOD', 'SLOW', 'LATE'];
  readonly gradeText = gradeText;
  readonly tag = buildingTag;
  readonly noc = NOC;
  readonly water = WATER;
  readonly far = farText;
  readonly count = plural;
  private map?: L.Map;
  private buildingLayer?: L.LayerGroup;
  private extra = new Map<string, L.LayerGroup>();
  private markers = new Map<string, { m: L.CircleMarker; r: number }>();

  readonly by = signal<'risk' | 'reach'>('risk');
  readonly dark = signal<boolean>(this.storedDark());
  readonly shownGrades = signal<Set<string>>(new Set(GRADES));
  readonly only = signal('all');
  readonly on = signal<Set<string>>(new Set(['hydrants', 'stations']));
  readonly selected = signal('');
  readonly visible = computed<FncMapBuilding[]>(() => {
    const fits = SHOW.find((s) => s.key === this.only())!.fits, risk = this.by() === 'risk';
    return (this.d()?.buildings ?? []).filter((b) => (!risk || this.shownGrades().has(b.grade)) && fits(b)).sort((a, b) => (risk ? b.score - a.score : (b.minutes ?? -1) - (a.minutes ?? -1)) || a.name.localeCompare(b.name));
  });

  ngAfterViewInit(): void {
    this.load();
  }

  ngOnDestroy(): void {
    this.map?.remove();
  }

  load(): void {
    this.failed.set(false);
    this.fnc.get<MapData>('/map').subscribe({ next: (d) => { this.d.set(d); setTimeout(() => this.drawMap(), 0); }, error: (e) => { console.warn(errorText(e)); this.failed.set(true); } });
  }

  gradeVar(g: string): string {
    return GRADE_VAR[g];
  }

  colourOf(b: FncMapBuilding): string {
    return this.by() === 'risk' ? GRADE_VAR[b.grade] : b.timely ? REACH[b.timely][1] : '--pj-slate';
  }

  gradeCount(g: string): number {
    return (this.d()?.buildings ?? []).filter((b) => b.grade === g).length;
  }

  reachCount(k: string): number {
    return this.visible().filter((b) => b.timely === k).length;
  }

  reachText(k: string): string {
    const r = this.d()?.response;
    return !r ? REACH[k][0] : k === 'GOOD' ? `Within ${r.goodMinutes} minutes` : k === 'SLOW' ? `Within ${r.lateMinutes} minutes` : `More than ${r.lateMinutes} minutes`;
  }

  inTheWay(b: FncMapBuilding): string[] {
    return hurdles(b, this.d()!.response);
  }

  colourBy(k: 'risk' | 'reach'): void {
    this.by.set(k);
    this.markers.forEach((x, no) => x.m.setStyle({ fillColor: tokenColour(this.colourOf(this.d()!.buildings.find((b) => b.buildingNo === no)!)) }));
    this.applyFilters();
  }

  toggleGrade(g: string): void {
    this.shownGrades.update((s) => this.flip(s, g));
    this.applyFilters();
  }

  setOnly(key: string): void {
    this.only.set(key);
    this.applyFilters();
  }

  toggleLayer(key: string): void {
    this.on.update((s) => this.flip(s, key));
    this.applyFilters();
  }

  private flip(s: Set<string>, k: string): Set<string> {
    const next = new Set(s);
    if (!next.delete(k)) next.add(k);
    return next;
  }

  setDark(on: boolean): void {
    this.dark.set(on);
    try {
      localStorage.setItem(DARK_KEY, on ? '1' : '0');
    } catch {
      /* storage blocked */
    }
  }

  /** Fly to a building, show its label and open it in the list. Pressing the open building again closes it. */
  focus(b: FncMapBuilding): void {
    this.markers.forEach((x) => x.m.setStyle({ radius: x.r, weight: 2 }));
    if (this.selected() === b.buildingNo) return this.selected.set('');
    this.selected.set(b.buildingNo);
    const hit = this.markers.get(b.buildingNo);
    if (!this.map || !hit) return;
    hit.m.setStyle({ radius: hit.r + 5, weight: 3 }).bringToFront();
    this.map.flyTo([b.latitude!, b.longitude!], Math.max(this.map.getZoom(), 15), { duration: 0.8 });
    this.map.once('moveend', () => hit.m.openTooltip());
  }

  private applyFilters(): void {
    if (!this.map || !this.buildingLayer) return;
    const show = new Set(this.visible().map((b) => b.buildingNo));
    this.markers.forEach((x, no) => (show.has(no) ? this.buildingLayer!.addLayer(x.m) : this.buildingLayer!.removeLayer(x.m)));
    this.extra.forEach((layer, key) => (this.on().has(key) ? layer.addTo(this.map!) : layer.remove()));
    this.markers.forEach((x, no) => show.has(no) && x.m.bringToFront()); // a building is never hidden under a hydrant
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
    this.extra.clear();
    // canvas renderer: one layer for every marker, so panning and zooming stay smooth
    this.map = L.map(this.mapEl.nativeElement, { center: [0, 0], zoom: 12, scrollWheelZoom: true, preferCanvas: true, zoomSnap: 0.5, wheelPxPerZoomLevel: 90 });
    L.tileLayer(TILES, { maxZoom: 19, updateWhenIdle: true, keepBuffer: 2, attribution: '&copy; OpenStreetMap contributors' }).addTo(this.map);
    const white = tokenColour('--pj-surface') || 'white', ink = (t: string) => tokenColour(t);
    const tip = (...lines: string[]): [string, L.TooltipOptions] => [lines.filter(Boolean).map((l, i) => (i ? `<span>${this.escape(l)}</span>` : `<strong>${this.escape(l)}</strong>`)).join(''), { direction: 'top', offset: [0, -8], className: 'fnc-tip', opacity: 1 }];
    const group = (key: string) => { const g = L.layerGroup(); this.extra.set(key, g); return g; };
    const dot = (g: L.LayerGroup, p: { lat: number; lng: number }, token: string, radius: number, ...lines: string[]) => L.circleMarker([p.lat, p.lng], { radius, color: white, weight: 1.5, fillColor: ink(token), fillOpacity: 1 }).bindTooltip(...tip(...lines)).addTo(g);

    const hydrants = group('hydrants'), water = ink('--pj-water');
    for (const h of d.hydrants) {
      // one that does not work covers nobody: hollow and red, with no reach drawn
      const off = h.state === 'BROKEN';
      if (!off) L.circle([h.lat, h.lng], { radius: d.response.hydrantReachM, color: water, weight: 1, fillColor: water, fillOpacity: 0.08, interactive: false }).addTo(hydrants);
      L.circleMarker([h.lat, h.lng], off ? { radius: 5, color: ink('--pj-problem-ink'), weight: 2.5, fillColor: white, fillOpacity: 1 } : { radius: 5, color: white, weight: 1.5, fillColor: water, fillOpacity: 1 })
        .bindTooltip(...tip(h.name, WATER[h.state].text + (h.bar == null ? '' : `, ${h.bar} bar`), h.testedAt ? `Tested ${dayText(h.testedAt)}` : '')).addTo(hydrants);
    }
    const stations = group('stations');
    for (const s of d.stations) L.marker([s.lat, s.lng], { icon: L.divIcon({ className: 'fnc-station', html: '<i class="ri-truck-line" aria-hidden="true"></i>', iconSize: [32, 32] }), title: s.name, alt: s.name, keyboard: false }).bindTooltip(...tip(s.name, plural(s.engines, 'fire engine'), s.phone || '')).addTo(stations);
    const places = group('places');
    for (const p of d.places) dot(places, p, '--pj-teal-ink', 4.5, p.name, p.kind === 'HOSPITAL' ? 'Hospital' : 'School');
    const trades = group('trades');
    for (const t of d.trades) dot(trades, t, '--pj-pending-ink', 5, t.name, t.kind);
    const fires = group('fires');
    for (const f of d.fires) dot(fires, f, '--pj-problem-ink', 5, `Fire on ${dayText(f.at)}`, f.place);

    this.buildingLayer = L.layerGroup().addTo(this.map);
    const pts: L.LatLngTuple[] = [];
    for (const b of d.buildings) {
      const r = b.grade === 'SEVERE' ? 11 : b.grade === 'HIGH' ? 9 : 7;
      const m = L.circleMarker([b.latitude!, b.longitude!], { radius: r, color: white, weight: 2, fillColor: ink(this.colourOf(b)), fillOpacity: 0.95 })
        .bindTooltip(...tip(b.name, `${gradeText(b.grade)} risk`, b.minutes == null ? '' : `An engine is there in about ${b.minutes} minutes`))
        .on('mouseover', () => this.selected() !== b.buildingNo && m.setStyle({ radius: r + 4, weight: 3 }).bringToFront())
        .on('mouseout', () => this.selected() !== b.buildingNo && m.setStyle({ radius: r, weight: 2 }))
        .on('click', () => this.focus(b));
      this.markers.set(b.buildingNo, { m, r });
      pts.push([b.latitude!, b.longitude!]);
    }
    for (const x of [...d.stations, ...d.hydrants]) if (!d.buildings.length) pts.push([x.lat, x.lng]);
    if (pts.length) this.map.fitBounds(L.latLngBounds(pts).pad(0.15));
    this.applyFilters();
  }

  private escape(s: string): string {
    const div = document.createElement('div');
    div.textContent = s;
    return div.innerHTML;
  }
}
