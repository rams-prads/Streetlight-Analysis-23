import {
  AfterViewInit, Component, ElementRef, HostListener, OnDestroy, ViewChild, ViewEncapsulation, computed, effect, inject, signal, untracked,
} from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { Subject, Subscription, of } from 'rxjs';
import { catchError, debounceTime, distinctUntilChanged, switchMap } from 'rxjs/operators';
import {
  GisBBox, GisBasemap, GisConfig, GisDrawShape, GisIdentify, GisLayer, GisMapZone, GisNearItem, GisPlaces, GisSearchItem, GisShapeKind, GisStop,
  GisTrail, GisView, GisVisit, GisWardSummary,
} from '../../core/models/gis.model';
import { GisService } from '../../core/services/gis.service';
import { KeycloakAuthService } from '../../core/services/keycloak.service';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { GisDataPanelComponent } from './gis-data-panel.component';
import { GisDayPanelComponent } from './gis-day-panel.component';
import { GisVisitsPanelComponent } from './gis-visits-panel.component';
import { GisVendingPanelComponent } from './gis-vending-panel.component';
import { GisDrivePanelComponent, GisWardChoice } from './gis-drive-panel.component';
import { GisNearPanelComponent } from './gis-near-panel.component';
import { GisI18nService } from './gis-i18n';
import { GisLayersPanelComponent } from './gis-layers-panel.component';
import { GisLegendPanelComponent } from './gis-legend-panel.component';
import { GisMapEngine, bboxOf, previewTile } from './gis-map.engine';
import { GisPassportComponent } from './gis-passport.component';
import { GisPlacesPanelComponent } from './gis-places-panel.component';
import { GisImportDialogComponent } from './dialogs/gis-import-dialog.component';

type Panel = 'places' | 'layers' | 'legend' | 'data' | 'near' | 'drive' | 'day' | 'visits' | 'vending' | null;
type Snap = 'peek' | 'half' | 'full';

const NOTICE_KEY = 'urban_gis_notice_dismissed';
const BASEMAP_KEY = 'urban_gis_basemap';

/**
 * City Map workspace (/gis): one map that every module publishes its layers to (SRS v2 4.2, PLT-FR-036).
 *
 * Map first (spec 7.4): the navy rail carries the map's tools (your places, layers, legend, search, map data), a search bar
 * with a breadcrumb (city > ward > place) runs across the top, one floating panel opens beside the rail, the map controls
 * and the base map picker sit on the right, and a passport card shows whatever is clicked. The interface is always light;
 * the dark base map is one of the maps to choose. On a phone the rail is a bottom bar, and the panel and the card are sheets
 * that snap to three heights.
 */
@Component({
  selector: 'app-gis-workspace',
  standalone: true,
  encapsulation: ViewEncapsulation.None,
  imports: [IconComponent, GisLegendPanelComponent, GisLayersPanelComponent, GisPassportComponent, GisPlacesPanelComponent, GisDataPanelComponent, GisImportDialogComponent,
    GisDrivePanelComponent, GisNearPanelComponent, GisDayPanelComponent, GisVisitsPanelComponent, GisVendingPanelComponent],
  templateUrl: './gis-workspace.component.html',
  styleUrls: ['./gis-workspace.component.scss', './gis-compact.scss'],
})
export class GisWorkspaceComponent implements AfterViewInit, OnDestroy {
  @ViewChild('mapEl') mapEl!: ElementRef<HTMLDivElement>;
  @ViewChild('searchInput') searchInput?: ElementRef<HTMLInputElement>;
  private gis = inject(GisService);
  private route = inject(ActivatedRoute);
  private auth = inject(KeycloakAuthService);
  private host = inject(ElementRef<HTMLElement>);
  i18n = inject(GisI18nService);

  config = signal<GisConfig | null>(null);
  layers = signal<GisLayer[]>([]);
  visible = signal<{ [id: string]: boolean }>({});
  panel = signal<Panel>(this.wideScreen() ? 'layers' : null);
  basemap = signal('');
  is3d = signal(false);
  zoom = signal(0);
  cursor = signal<[number, number] | null>(null);
  selection = signal<GisIdentify | null>(null);
  ward = signal<GisWardSummary | null>(null);
  identifying = signal(false);
  error = signal(false);
  loading = computed(() => this.gis.pending() > 0);
  places = signal<GisPlaces | null>(null);
  /** The wards on the map, to pick from when planning a drive. */
  wardList = signal<GisWardChoice[]>([]);
  /** The corners of the area being drawn for a drive. */
  drawPoints = signal<[number, number][]>([]);
  /** The vending zone the map was opened on (?focus=vendzone:CODE). */
  vendZone = signal('');
  /** Where the map is looking, for "near me" on a computer with no position of its own. */
  mapCentre = () => this.engine?.centre() ?? null;
  isCitizen = computed(() => this.config()?.audience === 'citizen');
  importing = signal<GisShapeKind | null>(null);
  dataVersion = signal(0);
  noticeOpen = signal(!this.dismissed());
  basemapOpen = signal(false);
  cardOpen = computed(() => !!this.selection() || !!this.ward());

  /** Phone sheets: how far the panel and the card are pulled up. */
  sheet = signal<{ panel: Snap; card: Snap }>({ panel: 'half', card: 'half' });
  drag = signal<{ which: 'panel' | 'card'; px: number } | null>(null);

  query = signal('');
  results = signal<GisSearchItem[]>([]);
  resultsTotal = signal(0);
  searchOpen = signal(false);

  /** The person's first name, for the citizen's greeting. */
  firstName = computed(() => {
    const p: any = this.auth.userProfile();
    const full = String(p?.fullName || p?.full_name || p?.name || '').replace(/\s*\(.*\)\s*$/, '').trim();
    return full;
  });

  /** City > Ward > Place, from what is selected; each step zooms back out to it. */
  crumbs = computed(() => {
    const out: { label: string; run: () => void; current?: boolean }[] = [];
    const cfg = this.config();
    out.push({ label: cfg?.cityName || this.i18n.t('homeShort'), run: () => this.home() });
    const w = this.ward() || (this.selection()?.ward as any);
    if (w) out.push({ label: `${this.i18n.t('ward')} ${w.wardNumber}`, run: () => this.openWard(w.wardId) });
    const s = this.selection();
    const place = s?.property ? String(s.property.doorNo || s.property.upin).split(',')[0]
      : s?.connections?.[0]?.consumerNo || s?.trades?.[0]?.name || s?.suspects?.[0]?.refNo || s?.vending?.name;
    if (place) out.push({ label: place, run: () => s && this.engine?.flyTo(s.lng, s.lat, 18) });
    out[out.length - 1].current = true;
    return out;
  });

  private engine?: GisMapEngine;
  private loaded = new Set<string>();
  private wardBoxes = new Map<string, GisBBox>();
  private search$ = new Subject<string>();
  private subs = new Subscription();
  private focusRef: string | null = null;

  constructor() {
    this.subs.add(
      this.search$
        .pipe(
          debounceTime(220),
          distinctUntilChanged(),
          switchMap((q) => (q.trim().length < 2 ? of({ items: [], total: 0 }) : this.gis.search(q.trim(), 0, 8).pipe(catchError(() => of({ items: [], total: 0 }))))),
        )
        .subscribe((r) => {
          this.results.set(r.items);
          this.resultsTotal.set(r.total);
        }),
    );
    this.focusRef = this.route.snapshot.queryParamMap.get('focus');
    // a new ?focus= while the map is open (the top bar's search) goes straight to that place
    this.subs.add(
      this.route.queryParamMap.subscribe((q) => {
        const ref = q.get('focus');
        if (!ref || ref === this.focusRef || !this.engine) return;
        this.focusRef = ref;
        this.focus(ref);
      }),
    );
    // on a wide screen the panel and the card float beside the map's subject rather than on top of it
    effect(() => {
      const panel = this.panel();
      this.cardOpen();
      untracked(() => {
        this.applyInsets();
        // what a panel drew on the map goes with it, whatever closed it
        if (panel !== 'drive' && panel !== 'vending') this.setDrawing(false);
        if (panel !== 'day' && panel !== 'visits') this.engine?.showTrail(null);
        // pins step aside while a route or visit lines are being read, and come back after
        this.layers().forEach((l) => this.engine?.setVisible(l.id, this.shown(l)));
      });
    });
  }

  private applyInsets(): void {
    const wide = window.matchMedia?.('(min-width: 768px)').matches;
    this.engine?.setInsets(wide && this.panel() ? 330 : 0, wide && this.cardOpen() ? 380 : 0, wide ? 0 : this.cardOpen() || this.panel() ? 260 : 0);
  }

  /** The top bar's menu button opens and closes the panel here, as it opens the sidebar in the modules. */
  private navHandler = () => this.togglePanel(this.isCitizen() ? 'places' : 'layers');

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
        // the base map chosen last time, if the city still offers it
        const saved = this.savedBasemap();
        this.basemap.set(cfg.basemaps.find((b) => b.id === saved)?.id || cfg.basemaps[0]?.id || '');
        if (cfg.audience === 'citizen') {
          // a citizen comes for their own places: show them first, on a phone too
          if (!this.focusRef) this.panel.set('places');
          this.gis.places().subscribe({ next: (pl) => this.places.set(pl), error: () => this.places.set({ linkEnabled: false, properties: [], focus: null }) });
        }
        this.engine?.destroy();
        this.engine = new GisMapEngine(this.mapEl.nativeElement, cfg.basemaps, cfg.focus || cfg.extent, {
          ready: () => {
            this.showBasemap();
            this.applyInsets();
            this.engine?.fit(cfg.focus || cfg.extent, 16, false);
            this.loadLayers();
          },
          click: (lng, lat, hits) => this.identify(lng, lat, hits),
          move: (lng, lat) => this.cursor.set([lng, lat]),
          view: (zoom) => this.zoom.set(zoom),
          describe: (layerId, props) => this.describe(layerId, props),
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
        // wards first, so their outlines are known for the breadcrumb and the ward card
        r.layers.filter((l) => l.defaultOn || l.id === 'wards').forEach((l) => this.fetch(l));
        // links from a module can open a quick view and a panel: ?view=gaps&panel=drive
        const view = this.config()?.views.find((v) => v.id === this.route.snapshot.queryParamMap.get('view'));
        if (view) this.applyView(view);
        const panel = this.route.snapshot.queryParamMap.get('panel');
        if (panel === 'drive' && this.config()?.canPlanDrive) this.panel.set('drive');
        if (panel === 'near' && this.config()?.canNearMe) this.panel.set('near');
        if (panel === 'day' && this.config()?.canDayPlan) this.panel.set('day');
        if (panel === 'visits' && this.config()?.canWatchVisits) this.panel.set('visits');
        if (panel === 'vending' && (this.config()?.canMapVending || this.config()?.canVendingHere)) this.panel.set('vending');
        if (this.focusRef) this.focus(this.focusRef);
      },
      error: () => this.error.set(true),
    });
  }

  private fetch(layer: GisLayer): void {
    if (this.loaded.has(layer.id)) return;
    this.loaded.add(layer.id);
    this.gis.features(layer.id).subscribe({
      next: (fc) => {
        if (layer.id === 'wards') {
          fc.features.forEach((f) => {
            const b = bboxOf(f.geometry);
            if (b) this.wardBoxes.set(f.properties.wardId, b);
          });
          this.wardList.set(fc.features.map((f) => ({ wardId: f.properties.wardId, wardNumber: f.properties.wardNumber, wardName: f.properties.wardName }))
            .sort((a, b) => a.wardNumber - b.wardNumber));
        }
        this.engine?.setLayerData(layer, fc, this.shown(layer));
      },
      error: () => this.loaded.delete(layer.id),
    });
  }

  // ---- layers -----------------------------------------------------------------------------------------------------

  /** On the map now: switched on, and not a layer of pins while a panel's route or visit lines are being read. */
  private shown(layer: GisLayer): boolean {
    const reading = this.panel() === 'day' || this.panel() === 'visits';
    return !!this.visible()[layer.id] && !(reading && layer.geometry === 'point');
  }

  toggleLayer(id: string): void {
    this.setLayer(id, !this.visible()[id]);
  }

  setAll(on: boolean): void {
    this.layers().forEach((l) => this.setLayer(l.id, on));
  }

  applyView(v: GisView): void {
    const keep = new Set(v.layers);
    this.layers().forEach((l) => this.setLayer(l.id, keep.has(l.id)));
    if (v.layers.includes('ptx-footprints') && !this.is3d()) this.toggle3d();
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
      const boxes = fc.features.map((f) => bboxOf(f.geometry)).filter((b): b is GisBBox => !!b);
      if (!boxes.length) return;
      this.engine?.fit([Math.min(...boxes.map((b) => b[0])), Math.min(...boxes.map((b) => b[1])), Math.max(...boxes.map((b) => b[2])),
        Math.max(...boxes.map((b) => b[3]))], Math.max(layer.minZoom + 0.5, 15));
    });
  }

  togglePanel(p: Exclude<Panel, null>): void {
    this.panel.set(this.panel() === p ? null : p);
    if (this.panel() && !this.wideScreen()) this.snapTo('panel', 'half');
  }

  panelName(): string {
    const p = this.panel();
    return this.i18n.t(p === 'places' ? 'myPlaces' : p === 'legend' ? 'legend' : p === 'data' ? 'data' : p === 'near' ? 'nearMe'
      : p === 'drive' ? 'planDrive' : p === 'day' ? 'myDay' : p === 'visits' ? 'visitsMade' : p === 'vending' ? 'vending' : 'layers');
  }

  /** The rail's Search: puts the cursor in the search bar and shows what was found last. */
  openSearch(): void {
    this.searchOpen.set(true);
    this.searchInput?.nativeElement.focus();
  }

  shapesLoaded(k: GisShapeKind): void {
    this.dataVersion.update((n) => n + 1);
    const layer = this.layers().find((l) => l.id === k.layerId);
    if (!layer) return;
    this.loaded.delete(layer.id);
    if (this.visible()[layer.id] || layer.id === 'wards') this.fetch(layer);
    this.gis.config().subscribe((cfg) => this.config.set(cfg));
  }

  // ---- a drive picked on the map, and what is near ----------------------------------------------------------------

  setDrawing(on: boolean | GisDrawShape | null): void {
    this.drawPoints.set([]);
    this.engine?.stopDraw();
    if (!on) return;
    this.closeCard();
    this.engine?.startDraw((points) => this.drawPoints.set(points), on === true ? 'area' : on);
  }

  undoDraw(): void {
    this.engine?.undoDraw();
  }

  located(at: [number, number]): void {
    this.engine?.select({ type: 'Point', coordinates: at });
    this.engine?.flyTo(at[0], at[1], 17);
  }

  openNear(item: GisNearItem): void {
    if (!this.wideScreen()) this.snapTo('panel', 'peek');
    this.identify(item.lng, item.lat, []);
    this.applyInsets();
    this.engine?.flyTo(item.lng, item.lat, 18);
  }

  // ---- vending zones ----------------------------------------------------------------------------------------------

  /** Turns the vending layers on and goes to the zone chosen in the panel. */
  showZone(z: GisMapZone): void {
    this.showVendingLayers();
    if (z.shape) this.engine?.fit(z.shape.bbox, 18);
  }

  /** A zone's outline or spots changed: draw them again. */
  reloadVending(): void {
    for (const id of ['trl-vend-zones', 'trl-vend-spots', 'trl-vend-units']) {
      this.loaded.delete(id);
      const layer = this.layers().find((l) => l.id === id);
      if (layer) this.fetch(layer);
    }
    this.showVendingLayers();
  }

  showUnitLayer(): void {
    if (this.layers().some((l) => l.id === 'trl-vend-units') && !this.visible()['trl-vend-units']) this.setLayer('trl-vend-units', true);
  }

  private showVendingLayers(): void {
    for (const id of ['trl-vend-zones', 'trl-vend-spots']) {
      if (this.layers().some((l) => l.id === id) && !this.visible()[id]) this.setLayer(id, true);
    }
  }

  // ---- an inspector's day, and the visits made --------------------------------------------------------------------

  /** Draws a panel's route or visit lines and brings them into view. */
  showTrail(trail: GisTrail): void {
    this.engine?.showTrail(trail);
    this.applyInsets();
    this.engine?.fitPoints(trail.points.map((p) => p.at));
  }

  openStop(stop: GisStop): void {
    if (!this.wideScreen()) this.snapTo('panel', 'peek');
    this.engine?.flyTo(stop.lng, stop.lat, 18);
  }

  openVisit(v: GisVisit): void {
    const points = [[v.lng, v.lat], [v.shopLng, v.shopLat]].filter((p): p is [number, number] => p[0] != null && p[1] != null);
    if (!points.length) return;
    if (!this.wideScreen()) this.snapTo('panel', 'peek');
    this.engine?.fitPoints(points, 18);
  }

  // ---- map controls -----------------------------------------------------------------------------------------------

  setBasemap(id: string): void {
    this.basemap.set(id);
    this.basemapOpen.set(false);
    this.showBasemap();
    try {
      localStorage.setItem(BASEMAP_KEY, id);
    } catch {
      /* storage blocked: the choice lasts for this visit */
    }
  }

  /** Puts the chosen base map on, and lightens dark outlines when that map is the dark one. */
  private showBasemap(): void {
    const all = this.config()?.basemaps || [];
    this.engine?.setBasemap(this.basemap(), all);
    this.engine?.setTheme(all.find((b) => b.id === this.basemap())?.theme === 'dark');
  }

  private savedBasemap(): string | null {
    try {
      return localStorage.getItem(BASEMAP_KEY);
    } catch {
      return null;
    }
  }

  basemapLabel(b: GisBasemap): string {
    return ['light', 'dark', 'streets', 'satellite'].includes(b.id) ? this.i18n.t(b.id) : b.title;
  }

  /** A real tile of each base map around the city's middle, for the picker. */
  preview(b: GisBasemap): string {
    const e = this.config()?.extent;
    return e ? previewTile(b, (e[0] + e[2]) / 2, (e[1] + e[3]) / 2, 14) : '';
  }

  currentBasemap(): GisBasemap | undefined {
    return this.config()?.basemaps.find((b) => b.id === this.basemap());
  }

  toggle3d(): void {
    this.is3d.set(!this.is3d());
    this.engine?.set3d(this.is3d());
    // buildings stand up in 3D: put them on when tilting
    if (this.is3d() && this.layers().some((l) => l.id === 'ptx-footprints') && !this.visible()['ptx-footprints']) this.setLayer('ptx-footprints', true);
  }

  home(): void {
    const cfg = this.config();
    this.closeCard();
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

  dismissNotice(): void {
    this.noticeOpen.set(false);
    try {
      sessionStorage.setItem(NOTICE_KEY, '1');
    } catch {
      /* storage blocked: it shows again next visit */
    }
  }

  private dismissed(): boolean {
    try {
      return sessionStorage.getItem(NOTICE_KEY) === '1';
    } catch {
      return false;
    }
  }

  // ---- what is here -----------------------------------------------------------------------------------------------

  private identify(lng: number, lat: number, hits: any[]): void {
    // prefer the most specific thing clicked: a point, then a parcel or building, then a boundary
    const rank = (f: any) => (f.geometry?.type === 'Point' ? 0 : /parcel|footprint|my-property/.test(String(f.id)) ? 1 : 2);
    const hit = [...hits].sort((a, b) => rank(a) - rank(b))[0];
    this.searchOpen.set(false);
    this.basemapOpen.set(false);
    let at: [number, number] = [lng, lat];
    if (hit && hit.geometry?.type === 'Point') at = hit.geometry.coordinates as [number, number];
    this.engine?.select(hit && rank(hit) < 2 ? hit.geometry : { type: 'Point', coordinates: at });
    this.ward.set(null);
    this.identifying.set(true);
    this.selection.set({ lat: at[1], lng: at[0], ward: null, property: null, connections: [], complaints: [], trades: [], suspects: [], vending: null, own: false });
    if (!this.wideScreen()) this.snapTo('card', 'half');
    this.gis.identify(at[1], at[0]).subscribe({
      next: (r) => {
        this.identifying.set(false);
        if (!r.property && !r.connections.length && !r.trades?.length && !r.suspects?.length && !r.vending && r.ward) {
          // open ground: the ward at a glance
          this.engine?.select(null);
          this.openWard(r.ward.wardId, false);
          this.selection.set(null);
          return;
        }
        this.selection.set(r);
      },
      error: () => {
        this.identifying.set(false);
        this.selection.set(null);
      },
    });
  }

  openWard(wardId: string, fit = true): void {
    const box = this.wardBoxes.get(wardId);
    this.selection.set(null);
    this.identifying.set(true);
    this.gis.wardSummary(wardId).subscribe({
      next: (w) => {
        this.identifying.set(false);
        this.ward.set(w);
        const shape = w.bbox || box;
        if (fit && shape) this.engine?.fit(shape, 16);
      },
      error: () => this.identifying.set(false),
    });
  }

  zoomWard(w: GisWardSummary): void {
    this.engine?.fit(w.bbox || this.wardBoxes.get(w.wardId) || null, 16);
  }

  closeCard(): void {
    this.selection.set(null);
    this.ward.set(null);
    this.engine?.select(null);
  }

  /** Words for the hover tip. */
  describe(layerId: string, p: any): { title: string; detail?: string; tone?: string } | null {
    const pay = (status: string, amount: number) => ({
      detail: amount > 0 ? `${this.i18n.status(status)} · ${this.i18n.money(amount)}` : this.i18n.t('paid'),
      tone: status === 'ARREARS' ? 'bad' : amount > 0 ? 'warn' : 'ok',
    });
    if (p.cluster) return { title: this.i18n.t('pointsHere', { n: p.point_count }), detail: this.i18n.t('clickZoom') };
    switch (layerId) {
      case 'wards':
        return { title: `${this.i18n.t('ward')} ${p.wardNumber} · ${p.wardName}`, detail: p.zoneName };
      case 'zones':
        return { title: p.zoneName };
      case 'localities':
        return { title: p.name };
      case 'ptx-parcels':
      case 'ptx-properties':
        return { title: `${p.upin}`, ...pay(p.paymentStatus, Number(p.totalDue || 0)) };
      case 'ptx-footprints':
        return { title: p.upin || p.ref, detail: `${p.floors} floor${p.floors === 1 ? '' : 's'} · ${p.state === 'UNASSESSED' ? 'not on the tax roll' : p.state === 'MISMATCH' ? 'bigger than on record' : 'assessed'}`,
          tone: p.state === 'UNASSESSED' ? 'bad' : p.state === 'MISMATCH' ? 'warn' : 'ok' };
      case 'ptx-unassessed':
        return { title: 'Building not on the tax roll', detail: p.ref, tone: 'bad' };
      case 'ptx-mismatch':
        return { title: p.upin || 'Building', detail: `${p.differencePercent}% bigger on the map than on record`, tone: 'warn' };
      case 'wtr-connections':
        return { title: `${p.consumerNo} · ${p.consumerName}`, ...pay(p.paymentStatus, Number(p.totalDue || 0)) };
      case 'wtr-complaints':
      case 'my-complaints':
        return { title: `${p.complaintNo}`, detail: `${String(p.type || '').replace(/_/g, ' ').toLowerCase()} · ${this.i18n.status(p.state)}`,
          tone: p.state === 'OVERDUE' ? 'bad' : p.state === 'OPEN' ? 'warn' : 'ok' };
      case 'wtr-illegal':
        return { title: p.caseNo, detail: String(p.status || '').replace(/_/g, ' ').toLowerCase(), tone: 'warn' };
      case 'my-properties':
        return { title: this.i18n.t('yours'), ...pay(p.paymentStatus, Number(p.taxDue || 0)) };
      case 'my-connections':
        return { title: p.consumerNo, ...pay(p.paymentStatus, Number(p.netPayable || 0)) };
      case 'trl-trades':
      case 'trl-lapsed':
      case 'my-licences':
        return { title: p.name, detail: `${p.trade} · ${this.i18n.tradeState(p.state)}`,
          tone: p.state === 'IN_FORCE' ? 'ok' : p.state === 'RENEW_DUE' ? 'warn' : 'bad' };
      case 'trl-suspects':
        return { title: p.signText || p.refNo, detail: `${this.i18n.t('maybeUnlicensed')} · ${p.level === 'LIKELY' ? this.i18n.t('recordsAgree', { n: p.score }) : this.i18n.t('oneRecord')}`,
          tone: p.level === 'LIKELY' ? 'bad' : 'warn' };
      case 'trl-applications':
        return { title: p.name, detail: `${this.i18n.t('application')} ${p.applicationNo} · ${this.i18n.t(p.status === 'PAYMENT_DUE' ? 'paymentDue' : p.status === 'RETURNED' ? 'returned' : 'withDesk')}`,
          tone: p.status === 'RETURNED' ? undefined : 'warn' };
      case 'city-roads':
        return { title: p.name || this.i18n.t('roadWord'), detail: p.widthFt ? this.i18n.t('roadWidth', { w: p.widthFt }) : this.i18n.t('noWidth') };
      case 'city-landuse':
        return { title: p.useName, detail: p.approximate ? this.i18n.t('approxShortWord') : p.name };
      case 'city-places':
        return { title: p.name };
      case 'trl-vend-zones':
        return { title: p.name, detail: `${p.kindText} · ${p.hours}`, tone: p.kind === 'NONE' ? 'bad' : p.kind === 'RESTRICTED' ? 'warn' : 'ok' };
      case 'trl-vend-spots':
        return { title: `${this.i18n.t('spotWord')} ${p.spot} · ${p.zoneName}`, detail: p.holder ? `${p.holder} · ${p.goods}` : this.i18n.t('vacant'),
          tone: p.holder ? undefined : 'warn' };
      case 'trl-vend-units':
        return { title: p.name, detail: `${p.place} · ${p.hours}` };
      case 'trl-vend-actions':
        return { title: `${p.vendor} · ${p.refNo}`, detail: p.reason, tone: p.kind === 'WARNING' ? 'warn' : 'bad' };
      case 'trl-lost-fees':
        return { title: `${this.i18n.t('ward')} ${p.wardNumber} · ${p.wardName}`,
          detail: `${this.i18n.t('unpaidFees', { a: this.i18n.money(p.owed) })} · ${this.i18n.t('notRenewedCount', { n: p.notRenewed })}`,
          tone: p.band === 'HIGH' ? 'bad' : p.band === 'MID' ? 'warn' : undefined };
      case 'trl-ward-share':
        return { title: `${this.i18n.t('ward')} ${p.wardNumber} · ${p.wardName}`,
          detail: p.share == null ? this.i18n.t('noTrades') : `${this.i18n.t('licensedShare')} ${p.share}% · ${this.i18n.t('target', { g: p.goodShare })}`,
          tone: p.band === 'GOOD' ? 'ok' : p.band === 'FAIR' ? 'warn' : p.band === 'LOW' ? 'bad' : undefined };
      default:
        return p.label ? { title: p.label } : null;
    }
  }

  // ---- search -----------------------------------------------------------------------------------------------------

  onSearch(text: string): void {
    this.query.set(text);
    this.searchOpen.set(true);
    this.search$.next(text);
  }

  choose(item: GisSearchItem): void {
    this.searchOpen.set(false);
    this.query.set('');
    if (item.kind === 'ward') {
      this.openWard(item.ref);
      return;
    }
    if (item.lng == null || item.lat == null) return;
    if (item.kind === 'vendzone') {
      // a zone is looked at, not clicked: its layers go on and the map moves to it
      this.closeCard();
      this.showVendingLayers();
      this.engine?.flyTo(item.lng, item.lat, 17.5);
      return;
    }
    this.identify(item.lng, item.lat, []);
    this.applyInsets(); // the card is now open: centre the place in the part of the map it leaves visible
    this.engine?.flyTo(item.lng, item.lat, 18);
  }

  clearSearch(): void {
    this.query.set('');
    this.results.set([]);
    this.searchOpen.set(false);
  }

  /** ?focus=property:UPIN, connection:CONSUMER_NO, licence:LICENCE_NO or ward:WARD_ID (the "View on map" links and the top bar's search). */
  private focus(ref: string): void {
    const [kind, value] = ref.split(':');
    if (!value) return;
    if (kind === 'ward') {
      this.openWard(value);
      return;
    }
    if (kind === 'vendzone') {
      this.vendZone.set(value);
      if (this.config()?.canMapVending) this.panel.set('vending');
      this.showVendingLayers();
    }
    this.gis.search(value, 0, 5).subscribe((r) => {
      const item = r.items.find((i) => i.kind === kind && i.ref === value) || r.items[0];
      if (item) this.choose(item);
    });
  }

  /** Zooms to one of the citizen's properties and opens its card. */
  focusPlace(upin: string): void {
    const p = this.places()?.properties.find((x) => x.upin === upin);
    if (!p || p.lat == null) return;
    if (!this.wideScreen()) this.snapTo('panel', 'peek');
    this.identify(p.lng, p.lat, []);
    this.engine?.select(p.geometry || { type: 'Point', coordinates: [p.lng, p.lat] });
    this.applyInsets();
    const box = p.geometry ? bboxOf(p.geometry) : null;
    if (box) this.engine?.fit(box, 18.5);
    else this.engine?.flyTo(p.lng, p.lat, 18);
  }

  // ---- phone sheets -----------------------------------------------------------------------------------------------

  snapTo(which: 'panel' | 'card', s: Snap): void {
    this.sheet.update((v) => ({ ...v, [which]: s }));
  }

  /** Tapping the handle steps the sheet up, and from full back down to half. */
  cycleSheet(which: 'panel' | 'card'): void {
    const now = this.sheet()[which];
    this.snapTo(which, now === 'peek' ? 'half' : now === 'half' ? 'full' : 'half');
  }

  private dragStart: { y: number; h: number; moved: boolean } | null = null;

  dragDown(ev: PointerEvent, which: 'panel' | 'card'): void {
    const sheet = (ev.currentTarget as HTMLElement).closest('.gis-sheet') as HTMLElement;
    if (!sheet) return;
    this.dragStart = { y: ev.clientY, h: sheet.getBoundingClientRect().height, moved: false };
    (ev.currentTarget as HTMLElement).setPointerCapture(ev.pointerId);
    this.drag.set({ which, px: this.dragStart.h });
  }

  dragMove(ev: PointerEvent): void {
    if (!this.dragStart || !this.drag()) return;
    const dy = this.dragStart.y - ev.clientY;
    if (Math.abs(dy) > 4) this.dragStart.moved = true;
    this.drag.set({ which: this.drag()!.which, px: Math.max(96, this.dragStart.h + dy) });
  }

  dragUp(): void {
    const d = this.drag();
    const start = this.dragStart;
    this.drag.set(null);
    this.dragStart = null;
    if (!d || !start) return;
    if (!start.moved) {
      this.cycleSheet(d.which);
      return;
    }
    const stage = (this.host.nativeElement as HTMLElement).querySelector('.gis-stage') as HTMLElement;
    const h = stage?.clientHeight || window.innerHeight;
    const f = d.px / h;
    if (f < 0.12 && d.which === 'card') {
      this.closeCard();
      return;
    }
    if (f < 0.12 && d.which === 'panel') {
      this.panel.set(null);
      return;
    }
    this.snapTo(d.which, f < 0.33 ? 'peek' : f < 0.7 ? 'half' : 'full');
  }

  sheetHeight(which: 'panel' | 'card'): string | null {
    const d = this.drag();
    return d && d.which === which ? `${d.px}px` : null;
  }

  @HostListener('document:keydown.escape')
  onEscape(): void {
    if (this.searchOpen()) this.searchOpen.set(false);
    else if (this.basemapOpen()) this.basemapOpen.set(false);
    else if (this.cardOpen()) this.closeCard();
  }

  coordText(): string {
    const c = this.cursor();
    return c ? `${c[1].toFixed(5)}° N, ${c[0].toFixed(5)}° E` : '';
  }


  wideScreen(): boolean {
    return typeof window !== 'undefined' && !!window.matchMedia?.('(min-width: 768px)').matches;
  }
}
