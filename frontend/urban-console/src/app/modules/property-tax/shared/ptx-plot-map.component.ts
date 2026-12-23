import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, OnDestroy, effect, inject, input, output, signal, viewChild } from '@angular/core';
import type { Map as MlMap, Marker } from 'maplibre-gl';
import { GisService } from '../../../core/services/gis.service';
import { loadBasemaps, loadMapLibrary } from '../../../shared/ui/mini-map.component';

type Point = [number, number];

/** Every corner of a Polygon or MultiPolygon. */
function corners(shape: any): Point[] {
  const flat = (x: any): Point[] => (typeof x?.[0] === 'number' ? [x as Point] : (x || []).flatMap(flat));
  return flat(shape?.coordinates);
}

const token = (name: string): string => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/** A plot, whole or in numbered parts. While cutting, two clicks draw a line across it and report its ends (SRS PTX-FR-003). */
@Component({
  selector: 'app-ptx-plot-map',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="ptx-plot" [class.cutting]="cutting()">
      <div #box class="ptx-plot-canvas" role="img" [attr.aria-label]="label()"></div>
      @if (failed()) { <p class="ptx-plot-note" role="alert">The map could not load. Enter the areas by hand instead.</p> }
      @else if (cutting()) { <p class="ptx-plot-note" aria-live="polite">{{ started() ? 'Now click the other side of the plot.' : 'Click just outside one side of the plot to start a cut.' }}</p> }
    </div>
  `,
})
export class PtxPlotMapComponent implements AfterViewInit, OnDestroy {
  readonly shapes = input.required<any[]>();
  readonly cutting = input(false);
  readonly label = input('Map of the plot');
  readonly cut = output<{ start: Point; end: Point }>();
  private gis = inject(GisService);
  private box = viewChild.required<ElementRef<HTMLDivElement>>('box');
  readonly failed = signal(false);
  readonly started = signal<Point | null>(null);
  private map?: MlMap;
  private ml?: typeof import('maplibre-gl');
  private ready = false;
  private marks: Marker[] = [];
  private dead = false;

  constructor() {
    effect(() => {
      const shapes = this.shapes();
      this.started.set(null);
      this.draw(shapes);
    });
  }

  async ngAfterViewInit(): Promise<void> {
    try {
      this.ml = await loadMapLibrary();
      const base = (await loadBasemaps(this.gis))[0];
      if (this.dead) return;
      const all = this.shapes().flatMap(corners);
      if (!base || !all.length) throw new Error('nothing to draw');
      const west = Math.min(...all.map((p) => p[0])), east = Math.max(...all.map((p) => p[0]));
      const south = Math.min(...all.map((p) => p[1])), north = Math.max(...all.map((p) => p[1]));
      this.map = new this.ml.Map({
        container: this.box().nativeElement,
        style: { version: 8, sources: { base: { type: 'raster', tiles: base.tiles, tileSize: 256, attribution: base.attribution, maxzoom: base.maxZoom } }, layers: [{ id: 'base', type: 'raster', source: 'base' }] },
        bounds: [[west, south], [east, north]], fitBoundsOptions: { padding: 70, maxZoom: 20.5 }, maxZoom: 22, attributionControl: { compact: true }, dragRotate: false, pitchWithRotate: false, doubleClickZoom: false,
      });
      const empty = { type: 'FeatureCollection' as const, features: [] };
      this.map.on('load', () => {
        const map = this.map!;
        map.addSource('plot', { type: 'geojson', data: empty });
        map.addSource('line', { type: 'geojson', data: empty });
        map.addLayer({ id: 'plot-fill', type: 'fill', source: 'plot', paint: { 'fill-color': token('--pj-teal-ink'), 'fill-opacity': ['case', ['==', ['%', ['get', 'n'], 2], 0], 0.16, 0.34] } });
        map.addLayer({ id: 'plot-edge', type: 'line', source: 'plot', paint: { 'line-color': token('--pj-navy'), 'line-width': 2 } });
        map.addLayer({ id: 'cut', type: 'line', source: 'line', paint: { 'line-color': token('--pj-problem-ink'), 'line-width': 2, 'line-dasharray': [2, 1.5] } });
        this.ready = true;
        this.draw(this.shapes());
      });
      this.map.on('mousemove', (e) => {
        const from = this.started();
        if (from) this.line([from, [e.lngLat.lng, e.lngLat.lat]]);
      });
      this.map.on('click', (e) => {
        if (!this.cutting()) return;
        const here: Point = [e.lngLat.lng, e.lngLat.lat];
        const from = this.started();
        if (!from) {
          this.started.set(here);
          return;
        }
        this.started.set(null);
        this.line([]);
        this.cut.emit({ start: from, end: here });
      });
    } catch {
      this.failed.set(true);
    }
  }

  private line(points: Point[]): void {
    const data: any = { type: 'FeatureCollection', features: points.length ? [{ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: points } }] : [] };
    if (this.ready) (this.map!.getSource('line') as any).setData(data);
  }

  private draw(shapes: any[]): void {
    if (!this.ready || !this.ml) return;
    (this.map!.getSource('plot') as any).setData({ type: 'FeatureCollection', features: shapes.map((geometry, n) => ({ type: 'Feature', properties: { n }, geometry })) });
    this.line([]);
    this.marks.forEach((m) => m.remove());
    this.marks = shapes.length < 2 ? [] : shapes.map((s, i) => {
      const points = corners(s);
      const el = document.createElement('span');
      el.className = 'ptx-plot-no';
      el.textContent = String(i + 1);
      const mid = (k: 0 | 1) => (Math.min(...points.map((p) => p[k])) + Math.max(...points.map((p) => p[k]))) / 2;
      return new this.ml!.Marker({ element: el }).setLngLat([mid(0), mid(1)]).addTo(this.map!);
    });
  }

  ngOnDestroy(): void {
    this.dead = true;
    this.map?.remove();
  }
}
