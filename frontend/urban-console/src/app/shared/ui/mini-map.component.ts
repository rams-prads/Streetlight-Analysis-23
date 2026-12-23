import {
  AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, OnDestroy, ViewChild, effect, inject, input, output, signal,
} from '@angular/core';
import type { Map as MlMap, Marker } from 'maplibre-gl';
import { GisBasemap, GisConfig } from '../../core/models/gis.model';
import { GisService } from '../../core/services/gis.service';

/**
 * The map library is fetched only when a small map first opens (it is large), with its stylesheet and worker. Shared with
 * other maps on record screens (the Applications desk's map).
 */
let library: Promise<typeof import('maplibre-gl')> | null = null;
export function loadMapLibrary(): Promise<typeof import('maplibre-gl')> {
  if (!library) {
    library = import('maplibre-gl').then((ml) => {
      if (!document.querySelector('link[data-maplibre]')) {
        const link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = new URL('maplibre.css', document.baseURI).href;
        link.setAttribute('data-maplibre', '');
        document.head.appendChild(link);
      }
      ml.setWorkerUrl(new URL('vendor/maplibre/maplibre-gl-worker.mjs', document.baseURI).href);
      return ml;
    });
  }
  return library;
}

/** The City Map's settings (the base maps and the city's extent), asked for once per visit. */
let mapConfig: Promise<GisConfig> | null = null;
export function loadMapConfig(gis: GisService): Promise<GisConfig> {
  mapConfig ??= new Promise((resolve, reject) => gis.config().subscribe({ next: resolve, error: (e) => { mapConfig = null; reject(e); } }));
  return mapConfig;
}
export async function loadBasemaps(gis: GisService): Promise<GisBasemap[]> {
  return (await loadMapConfig(gis)).basemaps;
}

/**
 * A small map of one place, for a record screen (GIS phase G1): the record's pin on the city's light base map, a dashed ring
 * when the position is only approximate, and, while `picking`, a click or tap moves a draft pin and reports where.
 * The big map with every layer is the City Map (/gis); this one shows a single place and nothing else.
 */
@Component({
  selector: 'pj-mini-map',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="pj-mini-map" [class.picking]="picking()" [class.failed]="failed()">
      <div #mapEl class="pj-mini-map-canvas" role="img" [attr.aria-label]="label()"></div>
      @if (failed()) { <p class="pj-mini-map-note">The map could not load. The position is still kept with the record.</p> }
      @else if (picking()) { <p class="pj-mini-map-hint" aria-live="polite">{{ pickHint() }}</p> }
    </div>
  `,
  styles: [`
    :host { display: block; }
    .pj-mini-map { position: relative; isolation: isolate; border: 1px solid var(--pj-line); border-radius: 8px; overflow: hidden; background: var(--pj-line-soft); }
    .pj-mini-map.picking { border-color: var(--pj-teal-ink); box-shadow: 0 0 0 2px var(--pj-selected); }
    .pj-mini-map-canvas { height: 220px; width: 100%; }
    .pj-mini-map.picking .pj-mini-map-canvas { cursor: crosshair; }
    .pj-mini-map-hint, .pj-mini-map-note {
      position: absolute; left: 8px; right: 8px; top: 8px; margin: 0; padding: 6px 10px; border-radius: 6px;
      background: var(--pj-surface); color: var(--pj-navy); font-size: 0.8125rem; box-shadow: 0 1px 3px var(--pj-scrim);
    }
    .pj-mini-map.failed .pj-mini-map-canvas { height: 80px; }
    :host ::ng-deep .pj-mini-pin {
      width: 22px; height: 22px; border-radius: 50% 50% 50% 0; transform: rotate(-45deg); background: var(--pj-navy);
      border: 3px solid var(--pj-surface); box-shadow: 0 1px 4px var(--pj-scrim);
    }
    :host ::ng-deep .pj-mini-pin.draft { background: var(--pj-teal-ink); }
    :host ::ng-deep .pj-mini-ring {
      width: 96px; height: 96px; border-radius: 50%; border: 2px dashed var(--pj-slate); background: var(--pj-selected); opacity: 0.55;
      pointer-events: none;
    }
  `],
})
export class MiniMapComponent implements AfterViewInit, OnDestroy {
  @ViewChild('mapEl') mapEl!: ElementRef<HTMLDivElement>;
  private gis = inject(GisService);

  readonly lat = input<number | null>(null);
  readonly lng = input<number | null>(null);
  /** A sample or ward-centre position: drawn with a dashed ring, as "somewhere about here". */
  readonly approximate = input(false);
  readonly picking = input(false);
  readonly label = input('Map of where the trade stands');
  readonly pickHint = input('Click the map where the trade stands.');
  readonly picked = output<{ lng: number; lat: number }>();

  readonly failed = signal(false);
  private map?: MlMap;
  private ml?: typeof import('maplibre-gl');
  private pin?: Marker;
  private ring?: Marker;
  private draft?: Marker;

  constructor() {
    // the record's own pin follows its position; a finished pick clears the draft
    effect(() => {
      const lat = this.lat();
      const lng = this.lng();
      const approx = this.approximate();
      this.picking();
      this.draw(lat, lng, approx);
    });
  }

  async ngAfterViewInit(): Promise<void> {
    try {
      this.ml = await loadMapLibrary();
      const base = (await loadBasemaps(this.gis))[0];
      if (!base || !this.mapEl) throw new Error('no base map');
      this.map = new this.ml.Map({
        container: this.mapEl.nativeElement,
        style: {
          version: 8,
          sources: { base: { type: 'raster', tiles: base.tiles, tileSize: 256, attribution: base.attribution, maxzoom: base.maxZoom } },
          layers: [{ id: 'base', type: 'raster', source: 'base',
            ...(base.muted ? { paint: { 'raster-saturation': -0.88, 'raster-brightness-min': 0.22, 'raster-contrast': -0.18 } } : {}) }],
        },
        center: [this.lng() ?? 0, this.lat() ?? 0],
        zoom: this.lat() != null ? 16.5 : 1,
        attributionControl: { compact: true },
        dragRotate: false,
        pitchWithRotate: false,
      });
      this.map.on('click', (e) => {
        if (!this.picking()) return;
        this.placeDraft(e.lngLat.lng, e.lngLat.lat);
        this.picked.emit({ lng: e.lngLat.lng, lat: e.lngLat.lat });
      });
      // nothing to show yet: open on the city, not on the world
      if (this.lat() == null) {
        const extent = (await loadMapConfig(this.gis)).extent;
        if (extent && this.lat() == null && !this.draft) this.map.fitBounds(extent, { padding: 16, duration: 0 });
      }
      this.draw(this.lat(), this.lng(), this.approximate());
    } catch {
      this.failed.set(true);
    }
  }

  /** Puts the draft pin at a point (the phone's position, or a click) and centres on it. */
  placeDraft(lng: number, lat: number): void {
    if (!this.map || !this.ml) return;
    if (!this.draft) {
      const el = document.createElement('div');
      el.className = 'pj-mini-pin draft';
      this.draft = new this.ml.Marker({ element: el, anchor: 'bottom' });
    }
    this.draft.setLngLat([lng, lat]).addTo(this.map);
    this.map.easeTo({ center: [lng, lat], duration: 300 });
  }

  private draw(lat: number | null, lng: number | null, approx: boolean): void {
    if (!this.map || !this.ml) return;
    if (!this.picking()) {
      this.draft?.remove();
      this.draft = undefined;
    }
    this.pin?.remove();
    this.ring?.remove();
    if (lat == null || lng == null) return;
    if (approx) {
      const ring = document.createElement('div');
      ring.className = 'pj-mini-ring';
      this.ring = new this.ml.Marker({ element: ring, anchor: 'center' }).setLngLat([lng, lat]).addTo(this.map);
    }
    const el = document.createElement('div');
    el.className = 'pj-mini-pin';
    this.pin = new this.ml.Marker({ element: el, anchor: 'bottom' }).setLngLat([lng, lat]).addTo(this.map);
    this.map.jumpTo({ center: [lng, lat], zoom: Math.max(this.map.getZoom(), 16.5) });
  }

  ngOnDestroy(): void {
    this.map?.remove();
  }
}
