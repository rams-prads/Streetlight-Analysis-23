import { AfterViewInit, Component, ElementRef, OnDestroy, effect, inject, input, output, signal, viewChild } from '@angular/core';
import type { Map as MlMap, Marker } from 'maplibre-gl';
import { GrvHotspot } from '../../../core/models/grv.model';
import { GisService } from '../../../core/services/gis.service';
import { loadBasemaps, loadMapLibrary } from '../../../shared/ui/mini-map.component';

/** The hotspots of the page beside it, each a number: how many complaints came from there. Choosing one opens it in the list. */
@Component({
  selector: 'app-grv-spots-map',
  standalone: true,
  template: `
    <div class="grv-spots-map" role="region" aria-label="Map of the hotspots in the list">
      @if (failed()) { <p class="grv-spots-note">The map could not load. The list has every place.</p> }
      @else { <div #canvas class="grv-spots-canvas"></div> }
    </div>`,
})
export class GrvSpotsMapComponent implements AfterViewInit, OnDestroy {
  readonly spots = input.required<GrvHotspot[]>();
  readonly chosen = input('');
  readonly pick = output<GrvHotspot>();
  readonly failed = signal(false);
  private gis = inject(GisService);
  private canvas = viewChild<ElementRef<HTMLElement>>('canvas');
  private map = signal<MlMap | null>(null);
  private ml?: typeof import('maplibre-gl');
  private pins = new Map<string, { marker: Marker; el: HTMLButtonElement }>();
  private gone = false;

  constructor() {
    effect(() => this.draw(this.spots()));
    effect(() => {
      const id = this.chosen();
      const map = this.map();
      this.pins.forEach((p, key) => p.el.classList.toggle('open', key === id));
      const h = this.spots().find((x) => x.id === id);
      if (map && h?.latitude != null) map.easeTo({ center: [h.longitude!, h.latitude], zoom: Math.max(map.getZoom(), 15), duration: this.still() ? 0 : 450 });
    });
  }

  private still(): boolean {
    return typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
  }

  async ngAfterViewInit(): Promise<void> {
    try {
      this.ml = await loadMapLibrary();
      const base = (await loadBasemaps(this.gis))[0];
      const box = this.canvas()?.nativeElement;
      if (this.gone) return;
      if (!base || !box) throw new Error('no base map');
      const map = new this.ml.Map({
        container: box,
        style: {
          version: 8,
          sources: { base: { type: 'raster', tiles: base.tiles, tileSize: 256, attribution: base.attribution, maxzoom: base.maxZoom } },
          layers: [{ id: 'base', type: 'raster', source: 'base', ...(base.muted ? { paint: { 'raster-saturation': -0.88, 'raster-brightness-min': 0.22, 'raster-contrast': -0.18 } } : {}) }],
        },
        center: [0, 0], zoom: 1, attributionControl: { compact: true }, dragRotate: false, pitchWithRotate: false, cooperativeGestures: true,
      });
      map.addControl(new this.ml.NavigationControl({ showCompass: false }), 'top-right');
      this.map.set(map);
    } catch {
      this.failed.set(true);
    }
  }

  private draw(spots: GrvHotspot[]): void {
    const map = this.map();
    if (!map || !this.ml) return;
    this.pins.forEach((p) => p.marker.remove());
    this.pins.clear();
    const bounds = new this.ml.LngLatBounds();
    for (const h of spots) {
      if (h.latitude == null || h.longitude == null) continue;
      const el = document.createElement('button');
      el.type = 'button';
      el.className = `grv-spot-pin ${h.status.toLowerCase()}`;
      el.textContent = String(h.complaints);
      el.title = `${h.categoryEn}, ${h.complaints} complaints${h.wardNumber ? `, ward ${h.wardNumber}` : ''}`;
      el.setAttribute('aria-label', el.title);
      el.addEventListener('click', (e) => { e.stopPropagation(); this.pick.emit(h); });
      this.pins.set(h.id, { el, marker: new this.ml.Marker({ element: el }).setLngLat([h.longitude, h.latitude]).addTo(map) });
      bounds.extend([h.longitude, h.latitude]);
    }
    if (this.pins.size) map.fitBounds(bounds, { padding: 56, maxZoom: 15, duration: 0 });
  }

  ngOnDestroy(): void {
    this.gone = true;
    this.map()?.remove();
  }
}
