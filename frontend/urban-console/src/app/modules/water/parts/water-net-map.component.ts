import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, OnDestroy, effect, inject, input, model, output, signal, untracked, viewChild } from '@angular/core';
import type { GeoJSONSource, Map as MlMap, MapLayerMouseEvent, Marker, Popup } from 'maplibre-gl';
import { GeoShape, WaterArea, WaterAsset, WaterFault, WaterNetworkMap } from '../../../core/models/water-network.model';
import { GisService } from '../../../core/services/gis.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { loadBasemaps, loadMapLibrary } from '../../../shared/ui';
import { ASSET_LOOK, FAULT_WORDS, tokenColour } from '../network-utils';

type Point = [number, number];
export type DrawKind = '' | 'area' | 'line' | 'point';
export interface MapPick { what: 'area' | 'asset' | 'fault'; id: string }

const EMPTY_SET = { type: 'FeatureCollection' as const, features: [] as any[] };
const set = (features: any[]) => ({ type: 'FeatureCollection' as const, features });

/**
 * Water's network on the city's base map: pressure zones and DMAs, pipes, equipment and open leaks (SRS WTR-FR-001, 023, 034). A click
 * opens one. The same map draws: `draw` lets a person mark an area corner by corner, a pipe point by point, or one place.
 */
@Component({
  selector: 'app-water-net-map',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [IconComponent],
  template: `
    <div class="wtr-net-map" [class.drawing]="!!draw()" [class.small]="small()">
      <div #canvas class="wtr-net-canvas" role="application" [attr.aria-label]="label()"></div>
      @if (failed()) { <p class="wtr-net-note">The map could not load. The lists still work.</p> } @else {
        <div class="wtr-net-tools">
          <button type="button" (click)="zoom(1)" aria-label="Zoom in"><app-icon name="ri-add-line" [size]="20"></app-icon></button>
          <button type="button" (click)="zoom(-1)" aria-label="Zoom out"><app-icon name="ri-subtract-line" [size]="20"></app-icon></button>
          <button type="button" (click)="fit()" aria-label="Show everything" title="Show everything"><app-icon name="ri-fullscreen-line" [size]="20"></app-icon></button>
        </div>
        @if (draw()) {
          <div class="wtr-net-draw">
            <span role="status">{{ drawText() }}</span>
            @if (points().length && draw() !== 'point') {
              <button type="button" class="pj-btn pj-btn-secondary" (click)="undo()">Undo the last point</button>
              <button type="button" class="pj-btn pj-btn-tertiary" (click)="points.set([])">Start again</button>
            }
          </div>
        }
      }
    </div>
  `,
})
export class WaterNetMapComponent implements AfterViewInit, OnDestroy {
  readonly data = input<WaterNetworkMap | null>(null);
  readonly label = input('Map of the water network');
  readonly small = input(false);
  /** Layers switched off, by asset kind, 'AREAS' or 'FAULTS'. */
  readonly hidden = input<ReadonlySet<string>>(new Set());
  readonly selected = input<MapPick | null>(null);
  readonly draw = input<DrawKind>('');
  /** The corners or points drawn so far, as [longitude, latitude]. */
  readonly points = model<Point[]>([]);
  /** Named places on the map: the address of a trip, its vehicle. */
  readonly pins = input<{ longitude: number; latitude: number; text: string }[]>([]);
  readonly picked = output<MapPick>();

  private readonly canvas = viewChild.required<ElementRef<HTMLDivElement>>('canvas');
  private readonly gis = inject(GisService);
  readonly failed = signal(false);
  private readonly ready = signal(false);
  private map?: MlMap;
  private ml?: typeof import('maplibre-gl');
  private tip?: Popup;
  private names: Marker[] = [];
  private flags: Marker[] = [];
  private fitted = false;
  private gone = false;

  constructor() {
    effect(() => { if (this.ready()) this.fill(this.data(), this.hidden()); });
    effect(() => { if (this.ready()) this.mark(this.selected(), this.data()); });
    effect(() => { if (this.ready()) this.sketch(this.points(), this.draw()); });
    effect(() => {
      if (!this.ready()) return;
      this.flags.forEach((m) => m.remove());
      this.flags = this.pins().map((p) => new this.ml!.Marker({ element: tagOf('wtr-net-pin', p.text), anchor: 'bottom' }).setLngLat([p.longitude, p.latitude]).addTo(this.map!));
      if (this.pins().length && !this.draw() && !this.fitted) this.fit(0);
    });
  }

  drawText(): string {
    const n = this.points().length;
    if (this.draw() === 'point') return n ? 'Marked. Click again to move it.' : 'Click the map to mark the place.';
    if (this.draw() === 'line') return n < 2 ? 'Click along the pipe, from one end to the other.' : `${n} points. Keep clicking to go on.`;
    return n < 3 ? 'Click each corner of the area, going round it.' : `${n} corners. Keep clicking to add more.`;
  }

  async ngAfterViewInit(): Promise<void> {
    try {
      const ml = (this.ml = await loadMapLibrary());
      const base = (await loadBasemaps(this.gis))[0];
      if (this.gone) return;
      if (!base) throw new Error('no base map');
      const map = (this.map = new ml.Map({
        container: this.canvas().nativeElement,
        style: {
          version: 8,
          sources: { base: { type: 'raster', tiles: base.tiles, tileSize: 256, attribution: base.attribution, maxzoom: base.maxZoom } },
          layers: [{ id: 'base', type: 'raster', source: 'base', ...(base.muted ? { paint: { 'raster-saturation': -0.88, 'raster-brightness-min': 0.22, 'raster-contrast': -0.18 } } : {}) }],
        },
        center: [0, 0], zoom: 1, attributionControl: { compact: true }, dragRotate: false, pitchWithRotate: false,
      }));
      map.on('click', (e) => {
        if (this.draw() === 'point') this.points.set([[e.lngLat.lng, e.lngLat.lat]]);
        else if (this.draw()) this.points.update((p) => [...p, [e.lngLat.lng, e.lngLat.lat]]);
      });
      map.once('load', () => { if (!this.gone) { this.layers(map); this.ready.set(true); } });
      if (!this.data() && !this.points().length && !this.pins().length) this.centreOnCity();
      else if (!this.data() && this.points().length) map.once('load', () => this.fit(0));
    } catch {
      this.failed.set(true);
    }
  }

  /** With nothing of its own to show yet, the map opens on the city. */
  private centreOnCity(): void {
    this.gis.config().subscribe({ next: (c) => { if (c.extent && !this.fitted) this.map?.fitBounds(c.extent as any, { padding: 24, duration: 0 }); }, error: () => undefined });
  }

  private layers(map: MlMap): void {
    const c = tokenColour;
    for (const id of ['areas', 'pipes', 'things', 'faults', 'chosen', 'sketch']) map.addSource(id, { type: 'geojson', data: EMPTY_SET });
    map.addLayer({ id: 'area-fill', type: 'fill', source: 'areas', paint: { 'fill-color': ['match', ['get', 'kind'], 'ZONE', c('--pj-svc-tpl'), c('--pj-water')], 'fill-opacity': ['match', ['get', 'kind'], 'ZONE', 0.04, 0.09] } });
    map.addLayer({ id: 'area-line', type: 'line', source: 'areas', filter: ['==', ['get', 'kind'], 'DMA'], paint: { 'line-color': c('--pj-water'), 'line-width': 1.5 } });
    map.addLayer({ id: 'zone-line', type: 'line', source: 'areas', filter: ['==', ['get', 'kind'], 'ZONE'], paint: { 'line-color': c('--pj-svc-tpl'), 'line-width': 2.5, 'line-dasharray': [3, 2] } });
    map.addLayer({ id: 'pipe-case', type: 'line', source: 'pipes', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': c('--pj-surface'), 'line-width': ['+', ['get', 'width'], 3] } });
    map.addLayer({ id: 'pipe', type: 'line', source: 'pipes', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': ['case', ['get', 'working'], c('--pj-water'), c('--pj-problem-ink')], 'line-width': ['get', 'width'] } });
    map.addLayer({ id: 'chosen-line', type: 'line', source: 'chosen', filter: ['!=', ['geometry-type'], 'Point'], paint: { 'line-color': c('--pj-navy'), 'line-width': 5 } });
    map.addLayer({ id: 'chosen-ring', type: 'circle', source: 'chosen', filter: ['==', ['geometry-type'], 'Point'], paint: { 'circle-radius': 19, 'circle-color': c('--pj-saffron'), 'circle-opacity': 0.35, 'circle-stroke-color': c('--pj-navy'), 'circle-stroke-width': 2.5 } });
    for (const [kind, look] of Object.entries(ASSET_LOOK)) if (look.letter) for (const ok of [true, false]) this.icon(map, `${kind}-${ok}`, look.letter, c(look.token), ok);
    this.icon(map, 'FAULT', '!', c('--pj-problem-ink'), true, true);
    map.addLayer({ id: 'thing', type: 'symbol', source: 'things', layout: { 'icon-image': ['get', 'icon'], 'icon-allow-overlap': true, 'icon-size': ['interpolate', ['linear'], ['zoom'], 11, 0.55, 15, 1] } });
    map.addLayer({ id: 'fault', type: 'symbol', source: 'faults', layout: { 'icon-image': 'FAULT', 'icon-allow-overlap': true } });
    map.addLayer({ id: 'sketch-fill', type: 'fill', source: 'sketch', filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': c('--pj-teal-ink'), 'fill-opacity': 0.18 } });
    map.addLayer({ id: 'sketch-line', type: 'line', source: 'sketch', filter: ['!=', ['geometry-type'], 'Point'], paint: { 'line-color': c('--pj-teal-ink'), 'line-width': 3 } });
    map.addLayer({ id: 'sketch-dot', type: 'circle', source: 'sketch', filter: ['==', ['geometry-type'], 'Point'], paint: { 'circle-radius': 6, 'circle-color': c('--pj-surface'), 'circle-stroke-color': c('--pj-teal-ink'), 'circle-stroke-width': 3 } });

    this.tip = new this.ml!.Popup({ closeButton: false, closeOnClick: false, offset: 16, className: 'wtr-net-tip' });
    for (const [layer, what] of [['thing', 'asset'], ['fault', 'fault'], ['pipe', 'asset'], ['area-fill', 'area']] as [string, MapPick['what']][]) {
      map.on('click', layer, (e: MapLayerMouseEvent) => {
        if (this.draw() || e.defaultPrevented || !e.features?.length) return;
        e.preventDefault();  // what lies on top is the one opened
        this.picked.emit({ what, id: e.features[0].properties['id'] });
      });
      if (what === 'area') continue;
      map.on('mousemove', layer, (e: MapLayerMouseEvent) => {
        if (this.draw() || !e.features?.length) return;
        map.getCanvas().style.cursor = 'pointer';
        this.tip!.setLngLat(e.lngLat).setText(e.features[0].properties['tip']).addTo(map);
      });
      map.on('mouseleave', layer, () => { map.getCanvas().style.cursor = ''; this.tip!.remove(); });
    }
  }

  /** A disc with the thing's letter (a square for a leak); what does not work is hollow, so colour is never the only sign. */
  private icon(map: MlMap, id: string, letter: string, colour: string, full: boolean, square = false): void {
    const size = 56;
    const el = document.createElement('canvas');
    el.width = el.height = size;
    const g = el.getContext('2d');
    if (!g) return;
    g.beginPath();
    if (square) g.roundRect(7, 7, 42, 42, 10);
    else g.arc(28, 28, 22, 0, Math.PI * 2);
    g.fillStyle = full ? colour : tokenColour('--pj-surface');
    g.fill();
    g.lineWidth = full ? 4 : 5;
    g.strokeStyle = full ? tokenColour('--pj-surface') : tokenColour('--pj-problem-ink');
    if (!full) g.setLineDash([8, 5]);
    g.stroke();
    g.fillStyle = full ? tokenColour('--pj-on-dark') : tokenColour('--pj-problem-ink');
    g.font = '700 26px "Noto Sans", Arial, sans-serif';
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillText(letter, 28, 30);
    map.addImage(id, g.getImageData(0, 0, size, size), { pixelRatio: 2 });
  }

  private put(id: string, features: any[]): void {
    (this.map!.getSource(id) as GeoJSONSource).setData(set(features));
  }

  private fill(d: WaterNetworkMap | null, hidden: ReadonlySet<string>): void {
    const areas = hidden.has('AREAS') ? [] : (d?.areas || []).filter((a) => a.boundary);
    this.put('areas', areas.map((a) => ({ type: 'Feature', geometry: a.boundary, properties: { id: a.id, kind: a.kind } })));
    const shown = (d?.assets || []).filter((x) => !hidden.has(x.kind) && x.status !== 'RETIRED');
    const tip = (x: WaterAsset) => `${x.name} (${x.kindEn})${x.status === 'WORKING' ? '' : ': not working'}`;
    this.put('pipes', shown.filter((x) => x.line).map((x) => ({ type: 'Feature', geometry: x.line, properties: { id: x.assetNo, tip: tip(x), working: x.status === 'WORKING', width: Math.min(Math.max((x.sizeMm || 150) / 70, 2.5), 8) } })));
    this.put('things', shown.filter((x) => !x.line).map((x) => this.dot(x, { id: x.assetNo, tip: tip(x), icon: `${x.kind}-${x.status === 'WORKING'}` })));
    this.put('faults', (hidden.has('FAULTS') ? [] : d?.faults || []).map((f) => this.dot(f, { id: f.faultNo, tip: `${FAULT_WORDS[f.kind]}: ${f.address || f.description || f.faultNo}` })));
    this.write(areas);
    if (d && !this.fitted) this.fit(0);
  }

  private dot(x: { longitude: number; latitude: number }, properties: Record<string, unknown>) {
    return { type: 'Feature', geometry: { type: 'Point', coordinates: [x.longitude, x.latitude] }, properties };
  }

  /** DMA names on the map itself; the map's own text would need fonts from another server. */
  private write(areas: WaterArea[]): void {
    this.names.forEach((m) => m.remove());
    this.names = areas.filter((a) => a.kind === 'DMA').map((a) => {
      const box = this.box(ringsOf(a.boundary!));
      return new this.ml!.Marker({ element: tagOf('wtr-net-name', a.name), anchor: 'top' }).setLngLat([(box[0] + box[2]) / 2, box[3]]).addTo(this.map!);
    });
  }

  private mark(pick: MapPick | null, d: WaterNetworkMap | null): void {
    const asset = pick?.what === 'asset' ? d?.assets.find((x) => x.assetNo === pick.id) : null;
    const fault: WaterFault | null | undefined = pick?.what === 'fault' ? d?.faults.find((x) => x.faultNo === pick.id) : null;
    const area = pick?.what === 'area' ? d?.areas.find((x) => x.id === pick.id) : null;
    const place = asset || fault;
    this.put('chosen', asset?.line ? [{ type: 'Feature', geometry: asset.line, properties: {} }] : place ? [this.dot(place, {})]
      : area?.boundary ? ringsOf(area.boundary).map((r) => ({ type: 'Feature', geometry: { type: 'LineString', coordinates: r }, properties: {} })) : []);
    if (place) this.map!.easeTo({ center: [place.longitude, place.latitude], zoom: Math.max(this.map!.getZoom(), 14), duration: calm() ? 0 : 450 });
  }

  private sketch(points: Point[], draw: DrawKind): void {
    const dots = points.map((p) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: p }, properties: {} }));
    const shape = draw === 'area' && points.length > 2 ? { type: 'Polygon', coordinates: [[...points, points[0]]] } : points.length > 1 && draw !== 'point' ? { type: 'LineString', coordinates: points } : null;
    this.put('sketch', [...(shape ? [{ type: 'Feature', geometry: shape, properties: {} }] : []), ...dots]);
    this.canvas().nativeElement.classList.toggle('wtr-crosshair', !!draw);
  }

  undo(): void {
    this.points.update((p) => p.slice(0, -1));
  }

  zoom(by: number): void {
    this.map?.easeTo({ zoom: this.map.getZoom() + by, duration: calm() ? 0 : 200 });
  }

  fit(duration = calm() ? 0 : 450): void {
    const d = untracked(this.data);
    const all: Point[] = [...untracked(this.points), ...untracked(this.pins).map((p) => [p.longitude, p.latitude] as Point), ...(d?.areas || []).flatMap((a) => (a.boundary ? ringsOf(a.boundary).flat() : [])),
      ...(d?.assets || []).flatMap((x) => (x.line ? (x.line.coordinates as Point[]) : [[x.longitude, x.latitude] as Point])), ...(d?.faults || []).map((f) => [f.longitude, f.latitude] as Point)];
    if (!all.length || !this.map) {
      if (!this.fitted) this.centreOnCity();
      return;
    }
    this.fitted = true;
    const b = this.box([all]);
    this.map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 40, maxZoom: 16.5, duration });
  }

  private box(rings: Point[][]): [number, number, number, number] {
    const p = rings.flat();
    return p.reduce((b, [x, y]) => [Math.min(b[0], x), Math.min(b[1], y), Math.max(b[2], x), Math.max(b[3], y)], [180, 90, -180, -90] as [number, number, number, number]);
  }

  ngOnDestroy(): void {
    this.gone = true;
    this.map?.remove();
  }
}

function ringsOf(g: GeoShape): Point[][] {
  return g.type === 'MultiPolygon' ? g.coordinates.map((p: Point[][]) => p[0]) : [g.coordinates[0]];
}

function tagOf(className: string, text: string): HTMLElement {
  const el = document.createElement('span');
  el.className = className;
  el.textContent = text;
  return el;
}

/** The person asked their device for less movement. */
function calm(): boolean {
  return typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
}
