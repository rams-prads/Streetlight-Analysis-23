import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, OnDestroy, effect, inject, input, model, signal, viewChild } from '@angular/core';
import type { GeoJSONSource, Map as MlMap } from 'maplibre-gl';
import { GisService } from '../../core/services/gis.service';
import { IconComponent } from '../components/icon/icon.component';
import { loadBasemaps, loadMapLibrary } from './mini-map.component';

export type ShapePoint = [number, number];
export type ShapeKind = 'area' | 'line' | 'point';
export interface ShapeGeometry { type: string; coordinates: any }
/** Something else drawn for comparison: a clash, a neighbour. */
export interface ShapeBeside { geometry: ShapeGeometry; problem?: boolean; /** A colour token: drawn as a filled piece with a thin edge, such as one plot of many. */ tint?: string }

const none = () => ({ type: 'FeatureCollection' as const, features: [] as any[] });
const asSet = (features: any[]) => ({ type: 'FeatureCollection' as const, features });
const asFeature = (geometry: ShapeGeometry, properties = {}) => ({ type: 'Feature', geometry, properties });

/** The points of a drawn shape, to go on drawing it; the ring's repeated last corner is left out. */
export function pointsOfShape(g: ShapeGeometry | null | undefined): ShapePoint[] {
  if (!g) return [];
  if (g.type === 'Point') return [g.coordinates];
  if (g.type === 'LineString') return [...g.coordinates];
  return g.type === 'Polygon' ? g.coordinates[0].slice(0, -1) : [];
}

/** The shape the points make so far, or null while there are too few. */
export function shapeOfPoints(points: ShapePoint[], kind: ShapeKind): ShapeGeometry | null {
  if (kind === 'point') return points.length ? { type: 'Point', coordinates: points[0] } : null;
  if (kind === 'line') return points.length > 1 ? { type: 'LineString', coordinates: points } : null;
  return points.length > 2 ? { type: 'Polygon', coordinates: [[...points, points[0]]] } : null;
}

function everyPoint(coordinates: any): ShapePoint[] {
  return typeof coordinates?.[0] === 'number' ? [coordinates as ShapePoint] : (coordinates || []).flatMap(everyPoint);
}

function colour(token: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(token).trim() || 'gray';
}

function calm(): boolean {
  return typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
}

/**
 * A place, a route or a plot on the city's base map: shown when `shape` is given, drawn point by point when `draw` is. Others can be shown
 * beside it, those in the way in red.
 *
 *   <pj-shape-map draw="line" [(points)]="route" label="The route" />
 */
@Component({
  selector: 'pj-shape-map',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [IconComponent],
  template: `
    <div class="sm" [class.drawing]="!!draw()">
      <div #canvas class="sm-canvas" role="application" [attr.aria-label]="label()"></div>
      @if (failed()) { <p class="sm-note">{{ te() ? 'మ్యాప్ తెరవలేదు.' : 'The map could not load.' }}</p> } @else {
        <div class="sm-tools">
          <button type="button" (click)="zoom(1)" aria-label="Zoom in"><app-icon name="ri-add-line" [size]="20"></app-icon></button>
          <button type="button" (click)="zoom(-1)" aria-label="Zoom out"><app-icon name="ri-subtract-line" [size]="20"></app-icon></button>
          <button type="button" (click)="fit()" aria-label="Show all of it" title="Show all of it"><app-icon name="ri-fullscreen-line" [size]="20"></app-icon></button>
        </div>
        @if (draw()) {
          <div class="sm-draw">
            <span role="status">{{ words() }}</span>
            @if (points().length && draw() !== 'point') {
              <button type="button" class="pj-btn pj-btn-secondary" (click)="points.set(points().slice(0, -1))">{{ te() ? 'చివరి బిందువు తీసివేయండి' : 'Undo the last point' }}</button>
              <button type="button" class="pj-btn pj-btn-tertiary" (click)="points.set([])">{{ te() ? 'మళ్లీ మొదలుపెట్టండి' : 'Start again' }}</button>
            }
          </div>
        }
      }
    </div>
  `,
  styles: `
    :host { display: block; min-width: 0; }
    .sm { position: relative; isolation: isolate; height: 260px; border: 1px solid var(--pj-line); border-radius: var(--pj-radius-md); overflow: hidden; background: var(--pj-canvas); }
    .sm.drawing { height: 340px; }
    .sm-canvas { position: absolute; inset: 0; width: 100%; height: 100%; }
    .sm.drawing ::ng-deep .maplibregl-canvas { cursor: crosshair; }
    .sm-tools { position: absolute; top: var(--pj-space-3); right: var(--pj-space-3); z-index: 2; display: flex; flex-direction: column; border: 1px solid var(--pj-line); border-radius: var(--pj-radius-sm); overflow: hidden; background: var(--pj-surface); }
    .sm-tools button { display: grid; place-items: center; width: var(--pj-touch-min); height: var(--pj-touch-min); border: 0; background: transparent; color: var(--pj-navy); cursor: pointer; }
    .sm-tools button + button { border-top: 1px solid var(--pj-line); }
    .sm-tools button:hover { background: var(--pj-selected); }
    .sm-tools button:focus-visible { outline: var(--pj-focus-ring); outline-offset: -3px; }
    .sm-draw { position: absolute; left: var(--pj-space-3); right: var(--pj-space-3); bottom: var(--pj-space-3); z-index: 2; display: flex; flex-wrap: wrap; align-items: center; gap: var(--pj-space-2); padding: var(--pj-space-2) var(--pj-space-3); border: 1px solid var(--pj-line); border-radius: var(--pj-radius-sm); background: var(--pj-surface); }
    .sm-draw > span { flex: 1 1 10rem; }
    .sm-note { position: absolute; inset: 0; z-index: 2; display: grid; place-items: center; margin: 0; color: var(--pj-slate); }
  `,
})
export class ShapeMapComponent implements AfterViewInit, OnDestroy {
  readonly shape = input<ShapeGeometry | null>(null);
  readonly beside = input<ShapeBeside[]>([]);
  readonly draw = input<ShapeKind | ''>('');
  readonly points = model<ShapePoint[]>([]);
  readonly label = input('Map of the place');
  readonly te = input(false);
  readonly failed = signal(false);
  private readonly canvas = viewChild.required<ElementRef<HTMLDivElement>>('canvas');
  private readonly gis = inject(GisService);
  private readonly ready = signal(false);
  private map?: MlMap;
  private fitted = false;
  private gone = false;

  constructor() {
    effect(() => {
      const draw = this.draw(), points = this.points(), shape = this.shape(), beside = this.beside();
      if (!this.ready()) return;
      const drawn = draw ? shapeOfPoints(points, draw) || (points.length > 1 ? { type: 'LineString', coordinates: points } : null) : shape;
      this.put('main', drawn && drawn.type !== 'Point' ? [asFeature(drawn)] : []);
      this.put('dots', draw ? points.map((p) => asFeature({ type: 'Point', coordinates: p })) : drawn?.type === 'Point' ? [asFeature(drawn)] : []);
      this.put('beside', beside.map((b) => asFeature(b.geometry, { problem: !!b.problem, tint: b.tint ? colour(b.tint) : '' })));
      if (!this.fitted && (drawn || beside.length)) this.fit(0);
    });
  }

  words(): string {
    const n = this.points().length, te = this.te();
    if (this.draw() === 'point') return n ? (te ? 'గుర్తించారు. మార్చడానికి మళ్లీ నొక్కండి.' : 'Marked. Click again to move it.') : te ? 'స్థలాన్ని గుర్తించడానికి మ్యాప్‌పై నొక్కండి.' : 'Click the map to mark the place.';
    if (this.draw() === 'line') return n < 2 ? (te ? 'మార్గం వెంట మొదటి నుండి చివరి వరకు నొక్కండి.' : 'Click along the route, from start to end.') : te ? `${n} బిందువులు. కొనసాగించడానికి నొక్కండి.` : `${n} points. Keep clicking to go on.`;
    return n < 3 ? (te ? 'స్థలం చుట్టూ ప్రతి మూలను నొక్కండి.' : 'Click each corner of the place, going round it.') : te ? `${n} మూలలు. మరిన్ని జోడించడానికి నొక్కండి.` : `${n} corners. Keep clicking to add more.`;
  }

  async ngAfterViewInit(): Promise<void> {
    try {
      const ml = await loadMapLibrary();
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
        this.fitted = true; // the map stays where the person is drawing
        const p: ShapePoint = [e.lngLat.lng, e.lngLat.lat];
        if (this.draw() === 'point') this.points.set([p]);
        else if (this.draw()) this.points.update((all) => [...all, p]);
      });
      map.once('load', () => {
        if (this.gone) return;
        this.layers(map);
        this.ready.set(true);
      });
      this.gis.config().subscribe({ next: (c) => { if (c.extent && !this.fitted && !this.gone) map.fitBounds(c.extent as any, { padding: 24, duration: 0 }); }, error: () => undefined });
    } catch {
      this.failed.set(true);
    }
  }

  private layers(map: MlMap): void {
    for (const id of ['beside', 'main', 'dots']) map.addSource(id, { type: 'geojson', data: none() });
    const besideInk = ['case', ['get', 'problem'], colour('--pj-problem-ink'), colour('--pj-slate')] as any;
    const tinted = ['!=', ['get', 'tint'], ''] as any;
    map.addLayer({ id: 'beside-fill', type: 'fill', source: 'beside', filter: ['all', tinted, ['==', ['geometry-type'], 'Polygon']], paint: { 'fill-color': ['get', 'tint'] as any, 'fill-opacity': 0.45 } });
    map.addLayer({ id: 'beside-line', type: 'line', source: 'beside', filter: ['!=', ['geometry-type'], 'Point'], layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': ['case', tinted, colour('--pj-navy'), besideInk] as any, 'line-width': ['case', tinted, 1.25, 4] as any, 'line-opacity': 0.75 } });
    map.addLayer({ id: 'beside-dot', type: 'circle', source: 'beside', filter: ['==', ['geometry-type'], 'Point'], paint: { 'circle-radius': 7, 'circle-color': besideInk, 'circle-stroke-color': colour('--pj-surface'), 'circle-stroke-width': 2 } });
    map.addLayer({ id: 'main-fill', type: 'fill', source: 'main', filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': colour('--pj-teal-ink'), 'fill-opacity': 0.18 } });
    map.addLayer({ id: 'main-line', type: 'line', source: 'main', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': colour('--pj-teal-ink'), 'line-width': 4 } });
    map.addLayer({ id: 'dots', type: 'circle', source: 'dots', paint: { 'circle-radius': 6, 'circle-color': colour('--pj-surface'), 'circle-stroke-color': colour('--pj-teal-ink'), 'circle-stroke-width': 3 } });
  }

  private put(id: string, features: any[]): void {
    (this.map!.getSource(id) as GeoJSONSource).setData(asSet(features) as any);
  }

  zoom(by: number): void {
    this.map?.easeTo({ zoom: this.map.getZoom() + by, duration: calm() ? 0 : 200 });
  }

  fit(duration = calm() ? 0 : 450): void {
    const all = [...this.points(), ...everyPoint(this.shape()?.coordinates), ...this.beside().flatMap((b) => everyPoint(b.geometry.coordinates))];
    if (!all.length || !this.map) return;
    this.fitted = true;
    const xs = all.map((p) => p[0]), ys = all.map((p) => p[1]);
    this.map.fitBounds([[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]], { padding: 48, maxZoom: 16.5, duration });
  }

  ngOnDestroy(): void {
    this.gone = true;
    this.map?.remove();
  }
}
