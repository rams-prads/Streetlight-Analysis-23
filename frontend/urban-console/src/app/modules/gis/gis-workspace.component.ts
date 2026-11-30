import {
  AfterViewInit, Component, ElementRef, HostListener, OnDestroy, ViewChild, ViewEncapsulation, computed, effect, inject, signal, untracked,
} from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { Subject, Subscription, of } from 'rxjs';
import { catchError, debounceTime, distinctUntilChanged, switchMap } from 'rxjs/operators';
import { GisConfig, GisIdentify, GisLayer, GisPlaces, GisSearchItem, GisShapeKind } from '../../core/models/gis.model';
import { GisService } from '../../core/services/gis.service';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { GisI18nService } from './gis-i18n';
import { GisInfoCardComponent } from './gis-info-card.component';
import { GisLayersPanelComponent } from './gis-layers-panel.component';
import { GisLegendComponent } from './gis-legend.component';
import { GisMapEngine, bboxOf } from './gis-map.engine';
import { GisPlacesPanelComponent } from './gis-places-panel.component';
import { GisDataPanelComponent } from './gis-data-panel.component';
import { GisImportDialogComponent } from './dialogs/gis-import-dialog.component';

type Panel = 'places' | 'layers' | 'legend' | 'data' | null;

/**
 * City Map workspace (/gis): one map that every module publishes its layers to (SRS v2 4.2, PLT-FR-036).
 * Left rail (Layers, Legend), a floating panel, search over the map, base map / 2D-3D / home / location / full screen on the
 * right, the "at this place" card for a click, and a status bar with the pointer's position, zoom and base map.
 * On a phone the rail is a bottom bar and the panel and the card are bottom sheets.
 */
@Component({
  selector: 'app-gis-workspace',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [IconComponent, GisLayersPanelComponent, GisLegendComponent, GisInfoCardComponent, GisPlacesPanelComponent, GisDataPanelComponent, GisImportDialogComponent],
  templateUrl: './gis-workspace.component.html',
  styleUrl: './gis-workspace.component.scss',
})
export class GisWorkspaceComponent implements AfterViewInit, OnDestroy {
  @ViewChild('mapEl') mapEl!: ElementRef<HTMLDivElement>;
  @ViewChild('searchInput') searchInput?: ElementRef<HTMLInputElement>;
  private gis = inject(GisService);
  private route = inject(ActivatedRoute);
  private host = inject(ElementRef<HTMLElement>);
  i18n = inject(GisI18nService);

  config = signal<GisConfig | null>(null);
  layers = signal<GisLayer[]>([]);
  visible = signal<{ [id: string]: boolean }>({});
  panel = signal<Panel>(this.wideScreen() ? 'layers' : null);
  basemap = signal('streets');
  is3d = signal(false);
  zoom = signal(0);
  cursor = signal<[number, number] | null>(null);
  selection = signal<GisIdentify | null>(null);
  identifying = signal(false);
  error = signal(false);
  loading = computed(() => this.gis.pending() > 0);
  /** A citizen's own properties, connections and complaints (citizens only). */
  places = signal<GisPlaces | null>(null);
  isCitizen = computed(() => this.config()?.audience === 'citizen');
  /** Administrators: the kind of shape being loaded, and a counter that refreshes the Map data panel after a load. */
  importing = signal<GisShapeKind | null>(null);
  dataVersion = signal(0);

  query = signal('');
  results = signal<GisSearchItem[]>([]);
  resultsTotal = signal(0);
  searchOpen = signal(false);
  basemapTitle = computed(() => this.config()?.basemaps.find((b) => b.id === this.basemap())?.title || '');

  private engine?: GisMapEngine;
  private loaded = new Set<string>();
  private search$ = new Subject<string>();
  private subs = new Subscription();
  private focusRef: string | null = null;

  constructor() {
    this.subs.add(
      this.search$
        .pipe(
          debounceTime(250),
          distinctUntilChanged(),
          switchMap((q) => (q.trim().length < 2 ? of({ items: [], total: 0 }) : this.gis.search(q.trim(), 0, 8).pipe(catchError(() => of({ items: [], total: 0 }))))),
        )
        .subscribe((r) => {
          this.results.set(r.items);
          this.resultsTotal.set(r.total);
        }),
    );
    this.focusRef = this.route.snapshot.queryParamMap.get('focus');
    // on a wide screen the panel and the card float beside the map's subject rather than on top of it
    effect(() => {
      this.panel();
      this.selection();
      untracked(() => this.applyInsets());
    });
  }

  private applyInsets(): void {
    const wide = window.matchMedia?.('(min-width: 768px)').matches;
    this.engine?.setInsets(wide && this.panel() ? 380 : 0, wide && this.selection() ? 420 : 0);
  }

  /** The top bar's menu button opens and closes the panel here, as it opens the sidebar in the modules. */
  private navHandler = () => this.togglePanel('layers');

  ngAfterViewInit(): void {
    window.addEventListener('urban:gis-nav', this.navHandler);
    this.start();
  }

  ngOnDestroy(): void {
    window.removeEventListener('urban:gis-nav', this.navHandler);
    this.subs.unsubscribe();
    this.engine?.destroy();
  }

  start(): void {
    this.error.set(false);
    this.gis.config().subscribe({
      next: (cfg) => {
        this.config.set(cfg);
        if (cfg.audience === 'citizen') {
          // a citizen comes for their own places: show them first, on a phone too
          if (!this.focusRef) this.panel.set('places');
          this.gis.places().subscribe({ next: (pl) => this.places.set(pl), error: () => this.places.set({ linkEnabled: false, properties: [], focus: null }) });
        }
        this.engine?.destroy();
        this.engine = new GisMapEngine(this.mapEl.nativeElement, cfg.basemaps, cfg.focus || cfg.extent, {
          ready: () => {
            this.applyInsets();
            this.engine?.fit(cfg.focus || cfg.extent, 16, false);
            this.loadLayers();
          },
          click: (lng, lat, hits) => this.identify(lng, lat, hits),
          move: (lng, lat) => this.cursor.set([lng, lat]),
          view: (zoom) => this.zoom.set(zoom),
        });
        this.zoom.set(this.engine.zoom());
      },
      error: () => this.error.set(true),
    });
  }

  private loadLayers(): void {
    this.gis.layers().subscribe({
      next: (r) => {
        this.layers.set(r.layers);
        const on: { [id: string]: boolean } = {};
        r.layers.forEach((l) => (on[l.id] = l.defaultOn));
        this.visible.set(on);
        r.layers.filter((l) => l.defaultOn).forEach((l) => this.fetch(l));
        if (this.focusRef) this.focus(this.focusRef);
      },
      error: () => this.error.set(true),
    });
  }

  private fetch(layer: GisLayer, then?: (data: any) => void): void {
    if (this.loaded.has(layer.id)) {
      then?.(null);
      return;
    }
    this.loaded.add(layer.id);
    this.gis.features(layer.id).subscribe({
      next: (fc) => {
        this.engine?.setLayerData(layer, fc, !!this.visible()[layer.id]);
        then?.(fc);
      },
      error: () => this.loaded.delete(layer.id),
    });
  }

  // ---- layers -----------------------------------------------------------------------------------------------------

  toggleLayer(id: string): void {
    this.setLayer(id, !this.visible()[id]);
  }

  setAll(on: boolean): void {
    this.layers().forEach((l) => this.setLayer(l.id, on));
  }

  private setLayer(id: string, on: boolean): void {
    this.visible.update((v) => ({ ...v, [id]: on }));
    const layer = this.layers().find((l) => l.id === id);
    if (!layer) return;
    if (on && !this.loaded.has(id)) this.fetch(layer);
    else this.engine?.setVisible(id, on);
  }

  zoomToLayer(id: string): void {
    const layer = this.layers().find((l) => l.id === id);
    if (!layer) return;
    if (!this.visible()[id]) this.setLayer(id, true);
    this.gis.features(id).subscribe((fc) => {
      const boxes = fc.features.map((f) => bboxOf(f.geometry)).filter((b): b is [number, number, number, number] => !!b);
      if (!boxes.length) return;
      this.engine?.fit([Math.min(...boxes.map((b) => b[0])), Math.min(...boxes.map((b) => b[1])), Math.max(...boxes.map((b) => b[2])),
        Math.max(...boxes.map((b) => b[3]))], Math.max(layer.minZoom + 0.5, 15));
    });
  }

  /** Zooms to one of the citizen's properties and opens its card. */
  focusPlace(upin: string): void {
    const p = this.places()?.properties.find((x) => x.upin === upin);
    if (!p || p.lat == null) return;
    if (!this.wideScreen()) this.panel.set(null); // on a phone the sheet would cover it
    this.identify(p.lng, p.lat, []);
    this.engine?.select(p.geometry || { type: 'Point', coordinates: [p.lng, p.lat] });
    this.applyInsets();
    const box = p.geometry ? bboxOf(p.geometry) : null;
    if (box) this.engine?.fit(box, 18.5);
    else this.engine?.flyTo(p.lng, p.lat, 18);
  }

  /** Surveyed shapes were loaded: refresh the counts and redraw that layer (and the boundary labels) from the server. */
  shapesLoaded(k: GisShapeKind): void {
    this.dataVersion.update((n) => n + 1);
    const layer = this.layers().find((l) => l.id === k.layerId);
    if (!layer) return;
    this.loaded.delete(layer.id);
    if (this.visible()[layer.id]) this.fetch(layer);
    this.gis.config().subscribe((cfg) => this.config.set(cfg));
  }

  togglePanel(p: Exclude<Panel, null>): void {
    this.panel.set(this.panel() === p ? null : p);
  }

  // ---- map controls -----------------------------------------------------------------------------------------------

  setBasemap(id: string): void {
    this.basemap.set(id);
    this.engine?.setBasemap(id, this.config()?.basemaps || []);
  }

  toggle3d(): void {
    this.is3d.set(!this.is3d());
    this.engine?.set3d(this.is3d());
    // buildings stand up in 3D: put them on when switching to it
    if (this.is3d() && this.layers().some((l) => l.id === 'ptx-footprints') && !this.visible()['ptx-footprints']) this.setLayer('ptx-footprints', true);
  }

  home(): void {
    const cfg = this.config();
    this.engine?.fit(cfg?.focus || cfg?.extent || null, 16);
  }

  zoomBy(delta: number): void {
    this.engine?.zoomBy(delta);
  }

  locate(): void {
    if (!navigator.geolocation) return;
    navigator.geolocation.getCurrentPosition((pos) => {
      this.engine?.flyTo(pos.coords.longitude, pos.coords.latitude, 17);
      this.engine?.select({ type: 'Point', coordinates: [pos.coords.longitude, pos.coords.latitude] });
    });
  }

  fullscreen(): void {
    const el = this.host.nativeElement.querySelector('.gis') as HTMLElement;
    if (document.fullscreenElement) document.exitFullscreen();
    else el?.requestFullscreen?.();
    setTimeout(() => this.engine?.resize(), 300);
  }

  // ---- what is here -----------------------------------------------------------------------------------------------

  private identify(lng: number, lat: number, hits: any[]): void {
    // prefer the most specific thing clicked: a point, then a parcel or building, then a boundary
    const rank = (f: any) => (f.geometry?.type === 'Point' ? 0 : /parcel|footprint|my-property/.test(String(f.id)) ? 1 : 2);
    const hit = [...hits].sort((a, b) => rank(a) - rank(b))[0];
    this.searchOpen.set(false);
    let at: [number, number] = [lng, lat];
    if (hit && hit.geometry?.type === 'Point') at = hit.geometry.coordinates as [number, number];
    this.engine?.select(hit && rank(hit) < 2 ? hit.geometry : { type: 'Point', coordinates: at });
    this.identifying.set(true);
    this.selection.set({ lat: at[1], lng: at[0], ward: null, property: null, connections: [], complaints: [], own: false });
    this.gis.identify(at[1], at[0]).subscribe({
      next: (r) => {
        this.selection.set(r);
        this.identifying.set(false);
      },
      error: () => {
        this.identifying.set(false);
        this.selection.set(null);
      },
    });
  }

  closeCard(): void {
    this.selection.set(null);
    this.engine?.select(null);
  }

  // ---- search -----------------------------------------------------------------------------------------------------

  onSearch(text: string): void {
    this.query.set(text);
    this.searchOpen.set(true);
    this.search$.next(text);
  }

  choose(item: GisSearchItem): void {
    this.searchOpen.set(false);
    this.query.set(item.label);
    if (item.bbox && item.kind === 'ward') {
      this.engine?.fit(item.bbox, 16);
      return;
    }
    if (item.lng == null || item.lat == null) return;
    this.identify(item.lng, item.lat, []);
    this.applyInsets(); // the card is now open: centre the place in the part of the map it leaves visible
    this.engine?.flyTo(item.lng, item.lat, 18);
  }

  clearSearch(): void {
    this.query.set('');
    this.results.set([]);
    this.searchOpen.set(false);
  }

  /** ?focus=property:UPIN or connection:CONSUMER_NO (the "View on map" links from the modules). */
  private focus(ref: string): void {
    const [kind, value] = ref.split(':');
    if (!value) return;
    this.gis.search(value, 0, 5).subscribe((r) => {
      const item = r.items.find((i) => i.kind === kind && i.ref === value) || r.items[0];
      if (item) this.choose(item);
    });
  }

  @HostListener('document:keydown.escape')
  onEscape(): void {
    if (this.searchOpen()) this.searchOpen.set(false);
    else if (this.selection()) this.closeCard();
  }

  coordText(): string {
    const c = this.cursor();
    return c ? `${c[1].toFixed(5)}° N, ${c[0].toFixed(5)}° E` : '—';
  }

  private wideScreen(): boolean {
    return typeof window !== 'undefined' && window.matchMedia?.('(min-width: 1024px)').matches;
  }
}
