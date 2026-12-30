import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, OnDestroy, computed, effect, inject, input, output, signal, viewChild, viewChildren } from '@angular/core';
import type { GeoJSONSource, Map as MlMap, Marker } from 'maplibre-gl';
import { GisService } from '../../../core/services/gis.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { loadBasemaps, loadMapConfig, loadMapLibrary } from '../../../shared/ui/mini-map.component';
import { ShapeGeometry } from '../../../shared/ui/shape-map.component';

export type UchMarkKind = 'parking' | 'booking' | 'event';
/** One thing on the map. `short` is written beside its picture ("12 of 40"); `text` is the line in its card; `go` is where its button leads. */
export interface UchMark { id: string; kind: UchMarkKind; /** In place of its kind's picture. */ icon?: string; lat: number; lng: number; geometry?: ShapeGeometry | null; title: string; short?: string; text: string; go: string; full?: boolean }
interface Group { key: string; marks: UchMark[]; lat: number; lng: number }

const ICON: Record<UchMarkKind, string> = { parking: 'ri-parking-line', booking: 'ri-calendar-check-line', event: 'ri-road-map-line' };

/** The middle of a line or an outline. */
export function middleOf(g: ShapeGeometry | null | undefined): { lat: number; lng: number } | null {
  const flat = (c: any): number[][] => (typeof c?.[0] === 'number' ? [c] : (c || []).flatMap(flat)), all = flat(g?.coordinates);
  if (!all.length) return null;
  if (g!.type === 'LineString') return { lng: all[Math.floor(all.length / 2)][0], lat: all[Math.floor(all.length / 2)][1] };
  const xs = all.map((p) => p[0]), ys = all.map((p) => p[1]);
  return { lng: (Math.min(...xs) + Math.max(...xs)) / 2, lat: (Math.min(...ys) + Math.max(...ys)) / 2 };
}

/** Marks whose pictures would touch on screen are shown as one, so nothing is hidden under anything else. */
export function groupMarks(marks: UchMark[], xy: (m: UchMark) => { x: number; y: number }, wide = 84, tall = 40): Group[] {
  const out: { at: { x: number; y: number }; marks: UchMark[] }[] = [];
  for (const m of marks) {
    const p = xy(m), near = out.find((g) => Math.abs(g.at.x - p.x) < wide && Math.abs(g.at.y - p.y) < tall);
    if (near) near.marks.push(m);
    else out.push({ at: p, marks: [m] });
  }
  return out.map((g) => ({ key: g.marks.map((m) => m.id).join('|'), marks: g.marks, lat: g.marks.reduce((s, m) => s + m.lat, 0) / g.marks.length, lng: g.marks.reduce((s, m) => s + m.lng, 0) / g.marks.length }));
}

/** The city's map with parking places, bookings and road events on it. A mark opens a card under the map's top edge; several close together open as a list. */
@Component({
  selector: 'app-uch-city-map',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [IconComponent],
  template: `
    <div class="cm" [style.height]="height()" (keydown.escape)="close()">
      <div #canvas class="cm-canvas" role="application" [attr.aria-label]="label()"></div>
      @if (failed()) { <p class="cm-note">The map could not load. The same places are in the lists.</p> } @else {
        <div hidden>
          @for (g of groups(); track g.key) {
            <button #pin type="button" class="cm-pin" [class]="'cm-pin ' + (g.marks.length > 1 ? 'many' : g.marks[0].kind)" [class.full]="g.marks.length === 1 && g.marks[0].full" [class.on]="open()?.key === g.key" [attr.data-key]="g.key"
              [attr.aria-label]="g.marks.length > 1 ? g.marks.length + ' things here: ' + names(g) : g.marks[0].title + ', ' + g.marks[0].text" (click)="choose(g, $event)">
              @if (g.marks.length > 1) { <b>{{ g.marks.length }}</b> here } @else { <app-icon [name]="g.marks[0].icon || icon[g.marks[0].kind]" [size]="16"></app-icon>@if (g.marks[0].short) { <span>{{ g.marks[0].short }}</span> } }
            </button>
          }
        </div>
        <div class="cm-tools">
          <button type="button" (click)="zoom(1)" aria-label="Zoom in"><app-icon name="ri-add-line" [size]="20"></app-icon></button>
          <button type="button" (click)="zoom(-1)" aria-label="Zoom out"><app-icon name="ri-subtract-line" [size]="20"></app-icon></button>
          <button type="button" (click)="fit()" aria-label="Show all of it" title="Show all of it"><app-icon name="ri-fullscreen-line" [size]="20"></app-icon></button>
        </div>
        @if (open(); as g) {
          <div class="cm-card" role="dialog" [attr.aria-label]="g.marks.length > 1 ? 'Things here' : g.marks[0].title">
            <ul>@for (m of g.marks; track m.id) { <li><app-icon [name]="m.icon || icon[m.kind]" [size]="18"></app-icon><div><button type="button" class="pj-row-link" (click)="go.emit(m.go)">{{ m.title }}</button><small>{{ m.text }}</small></div></li> }</ul>
            <button type="button" class="cm-close" (click)="close()" aria-label="Close"><app-icon name="ri-close-line" [size]="18"></app-icon></button>
          </div>
        }
      }
    </div>
  `,
  styles: `
    :host { display: block; min-width: 0; }
    .cm { position: relative; isolation: isolate; border: 1px solid var(--pj-line); border-radius: var(--pj-radius-md); overflow: hidden; background: var(--pj-canvas); }
    .cm-canvas { position: absolute; inset: 0; width: 100%; height: 100%; }
    .cm-note { position: absolute; inset: 0; display: grid; place-items: center; margin: 0; padding: var(--pj-space-4); color: var(--pj-slate); text-align: center; }
    .cm-tools { position: absolute; top: var(--pj-space-3); right: var(--pj-space-3); z-index: 2; display: flex; flex-direction: column; border: 1px solid var(--pj-line); border-radius: var(--pj-radius-sm); overflow: hidden; background: var(--pj-surface); }
    .cm-tools button { display: grid; place-items: center; width: var(--pj-touch-min); height: var(--pj-touch-min); border: 0; background: transparent; color: var(--pj-navy); cursor: pointer; }
    .cm-tools button + button { border-top: 1px solid var(--pj-line); }
    .cm-tools button:hover { background: var(--pj-selected); }
    .cm-tools button:focus-visible { outline: var(--pj-focus-ring); outline-offset: -3px; }
    .cm-pin { display: inline-flex; align-items: center; gap: var(--pj-space-1); min-height: 32px; padding: 0 var(--pj-space-3) 0 var(--pj-space-2); border: 2px solid var(--pj-surface); border-radius: var(--pj-radius-full); background: var(--pj-navy); color: var(--pj-on-dark); font-family: var(--pj-font); font-size: var(--pj-text-small); font-weight: var(--pj-weight-bold); font-variant-numeric: tabular-nums; white-space: nowrap; cursor: pointer; box-shadow: 0 1px 4px var(--pj-scrim); }
    .cm-pin::after { content: ''; position: absolute; inset: -6px; }
    .cm-pin.booking { background: var(--pj-teal-ink); padding: 0 var(--pj-space-2); }
    .cm-pin.event { background: var(--pj-chart-ahead-ink); padding: 0 var(--pj-space-2); }
    .cm-pin.full { background: var(--pj-problem-ink); }
    .cm-pin.many { background: var(--pj-surface); color: var(--pj-navy); border-color: var(--pj-navy); padding: 0 var(--pj-space-3); }
    .cm-pin:hover, .cm-pin.on { z-index: 3; box-shadow: 0 0 0 3px var(--pj-saffron); }
    .cm-pin:focus-visible { outline: var(--pj-focus-ring); outline-offset: 3px; }
    .cm-card { position: absolute; left: var(--pj-space-3); bottom: var(--pj-space-3); z-index: 3; width: min(20rem, calc(100% - 2 * var(--pj-space-3))); max-height: 70%; overflow: auto; padding: var(--pj-space-3) var(--pj-touch-min) var(--pj-space-3) var(--pj-space-3); border: 1px solid var(--pj-line); border-radius: var(--pj-radius-md); background: var(--pj-surface); box-shadow: 0 4px 16px var(--pj-scrim); }
    .cm-card ul { display: grid; gap: var(--pj-space-3); margin: 0; padding: 0; list-style: none; }
    .cm-card li { display: flex; gap: var(--pj-space-2); }
    .cm-card small { display: block; color: var(--pj-slate); font-size: var(--pj-text-small); }
    .cm-close { position: absolute; top: 0; right: 0; display: grid; place-items: center; width: var(--pj-touch-min); height: var(--pj-touch-min); border: 0; background: transparent; color: var(--pj-navy); cursor: pointer; }
    .cm-close:focus-visible { outline: var(--pj-focus-ring); outline-offset: -4px; }
  `,
})
export class UchCityMapComponent implements AfterViewInit, OnDestroy {
  readonly marks = input.required<UchMark[]>();
  readonly label = input('Map of the city');
  readonly height = input('340px');
  readonly go = output<string>();
  readonly icon = ICON;
  readonly failed = signal(false);
  readonly picked = signal('');
  private readonly ready = signal(false);
  private readonly moved = signal(0);
  private readonly canvas = viewChild.required<ElementRef<HTMLDivElement>>('canvas');
  private readonly pins = viewChildren<ElementRef<HTMLButtonElement>>('pin');
  private readonly gis = inject(GisService);
  private map?: MlMap;
  private ml?: typeof import('maplibre-gl');
  private onMap = new Map<string, Marker>();
  private gone = false;

  readonly groups = computed<Group[]>(() => {
    this.moved();
    return this.ready() ? groupMarks(this.marks(), (m) => this.map!.project([m.lng, m.lat])) : [];
  });
  /** Shuts the card, and puts the keyboard back on the pin it came from. */
  close(): void {
    const key = this.open()?.key;
    this.picked.set('');
    if (key) this.pins().find((p) => p.nativeElement.dataset['key'] === key)?.nativeElement.focus({ preventScroll: true });
  }

  readonly open = computed(() => this.groups().find((g) => g.marks.some((m) => m.id === this.picked())) || null);

  constructor() {
    // each pin the template draws is handed to the map, which keeps it in its place
    effect(() => {
      const pins = this.pins(), groups = this.groups();
      if (!this.ready()) return;
      for (const [key, marker] of this.onMap) if (!groups.some((g) => g.key === key)) { marker.remove(); this.onMap.delete(key); }
      for (const g of groups) {
        const el = pins.find((p) => p.nativeElement.dataset['key'] === g.key)?.nativeElement;
        if (el && !this.onMap.has(g.key)) this.onMap.set(g.key, new this.ml!.Marker({ element: el }).setLngLat([g.lng, g.lat]).addTo(this.map!));
      }
    });
    effect(() => {
      const marks = this.marks();
      if (!this.ready()) return;
      (this.map!.getSource('ways') as GeoJSONSource).setData({ type: 'FeatureCollection', features: marks.filter((m) => m.geometry).map((m) => ({ type: 'Feature', geometry: m.geometry as any, properties: { event: m.kind === 'event' } })) });
      this.fit(0);
    });
  }

  async ngAfterViewInit(): Promise<void> {
    try {
      const ml = (this.ml = await loadMapLibrary()), base = (await loadBasemaps(this.gis))[0], extent = (await loadMapConfig(this.gis)).extent as any;
      if (this.gone) return;
      if (!base) throw new Error('no base map');
      const ink = (t: string) => getComputedStyle(document.documentElement).getPropertyValue(t).trim() || 'gray';
      const map = (this.map = new ml.Map({
        container: this.canvas().nativeElement, cooperativeGestures: false, scrollZoom: false,
        style: {
          version: 8, sources: { base: { type: 'raster', tiles: base.tiles, tileSize: 256, attribution: base.attribution, maxzoom: base.maxZoom }, ways: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } } },
          layers: [{ id: 'base', type: 'raster', source: 'base', ...(base.muted ? { paint: { 'raster-saturation': -0.88, 'raster-brightness-min': 0.22, 'raster-contrast': -0.18 } } : {}) },
            { id: 'ways', type: 'line', source: 'ways', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-width': 5, 'line-opacity': 0.7, 'line-color': ['case', ['get', 'event'], ink('--pj-chart-ahead'), ink('--pj-navy')] } }],
        },
        ...(extent ? { bounds: extent, fitBoundsOptions: { padding: 24 } } : { center: [0, 0], zoom: 1 }), attributionControl: { compact: true }, dragRotate: false, pitchWithRotate: false,
      }));
      map.on('moveend', () => this.moved.update((n) => n + 1));
      map.on('resize', () => this.moved.update((n) => n + 1));
      map.once('load', () => { if (!this.gone) this.ready.set(true); });
    } catch {
      this.failed.set(true);
    }
  }

  names(g: Group): string {
    return g.marks.map((m) => m.title).join(', ');
  }

  choose(g: Group, e: Event): void {
    e.stopPropagation();
    this.picked.set(this.open()?.key === g.key ? '' : g.marks[0].id);
  }

  zoom(by: number): void {
    this.map?.easeTo({ zoom: this.map.getZoom() + by, duration: this.calm() ? 0 : 200 });
  }

  fit(duration = this.calm() ? 0 : 450): void {
    const all = this.marks();
    if (!all.length || !this.map) return;
    const xs = all.map((m) => m.lng), ys = all.map((m) => m.lat);
    this.map.fitBounds([[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]], { padding: { top: 64, bottom: 64, left: 64, right: 112 }, maxZoom: all.length === 1 ? 14 : 15.5, duration });
  }

  private calm(): boolean {
    return typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
  }

  ngOnDestroy(): void {
    this.gone = true;
    this.map?.remove();
  }
}
