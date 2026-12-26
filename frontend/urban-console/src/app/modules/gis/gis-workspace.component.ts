import {
  AfterViewInit, Component, ElementRef, HostListener, Injector, OnDestroy, ViewChild, ViewEncapsulation, afterNextRender, computed, effect, inject,
  signal, untracked,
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
import { GisDrawn, drawnHere } from './gis-drawn';
import { GisLayersPanelComponent } from './gis-layers-panel.component';
import { GisLegendPanelComponent } from './gis-legend-panel.component';
import { GisInsets, GisMapEngine, bboxOf, previewTile } from './gis-map.engine';
import { GisPassportComponent } from './gis-passport.component';
import { GisPlacesPanelComponent } from './gis-places-panel.component';
import { GisImportDialogComponent } from './dialogs/gis-import-dialog.component';

type Panel = 'places' | 'layers' | 'legend' | 'data' | 'near' | 'drive' | 'day' | 'visits' | 'vending' | null;
type Snap = 'peek' | 'half' | 'full';

const NOTICE_KEY = 'urban_gis_notice_dismissed';
const BASEMAP_KEY = 'urban_gis_basemap';
/** Shared with every module's sidebar: '1' when the person keeps the menu open. */
const RAIL_PIN_KEY = 'urban_nav_pinned';
/** '1' when the person keeps the map's left panel open instead of letting it tuck away. */
const PANEL_PIN_KEY = 'urban_gis_panel_pinned';
/** A screen with a mouse: the rail opens on hover and the panel tucks away. Touch screens keep tapping. */
const HOVER_SCREEN = '(min-width: 768px) and (hover: hover) and (pointer: fine)';
/** How long the pointer rests on the tucked tab before the panel opens, and how long after it leaves before it tucks. */
const OPEN_AFTER_MS = 150;
const TUCK_AFTER_MS = 700;

const PANEL_ICONS: Record<Exclude<Panel, null>, string> = {
  places: 'ri-home-heart-line', layers: 'ri-stack-line', legend: 'ri-palette-line', data: 'ri-database-2-line', near: 'ri-map-pin-user-line',
  drive: 'ri-route-line', day: 'ri-calendar-check-line', visits: 'ri-user-location-line', vending: 'ri-store-3-line',
};

/**
 * City Map workspace (/gis): one map that every module publishes its layers to (SRS v2 4.2, PLT-FR-036).
 *
 * Map first (spec 7.4): the navy rail carries the map's tools (your places, layers, legend, search, map data), a search bar
 * with a breadcrumb (city > ward > place) runs across the top, one floating panel opens beside the rail, the map controls
 * and the base map picker sit on the right, and a passport card shows whatever is clicked. The interface is always light;
 * the dark base map is one of the maps to choose. On a phone the rail is a bottom bar, and the panel and the card are sheets
 * that snap to three heights.
 *
 * With a mouse, the rail rests as icons and opens on hover (pinned open like the modules' sidebars), and the panel tucks into a
 * slim tab when the pointer has left it, unless it is pinned, being typed in, drawing on the map, or a dialog is open. Things move
 * only when the person does something, at the shared motion tokens' speeds, and the card eases between sizes instead of jumping.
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
  private injector = inject(Injector);
  i18n = inject(GisI18nService);

  config = signal<GisConfig | null>(null);
  layers = signal<GisLayer[]>([]);
  visible = signal<{ [id: string]: boolean }>({});
  panel = signal<Panel>(this.wideScreen() ? 'layers' : null);
  /** A screen with a mouse (see HOVER_SCREEN). */
  canTuck = signal(this.hoverScreen());
  /** The panel rests as its slim tab. On arrival it is tucked, so the map comes first. */
  tucked = signal(true);
  panelPinned = signal(this.stored(PANEL_PIN_KEY) === '1');
  railPinned = signal(this.stored(RAIL_PIN_KEY) === '1');
  isTucked = computed(() => this.canTuck() && this.tucked() && !this.panelPinned() && !!this.panel());
  panelIcon = computed(() => (this.panel() ? PANEL_ICONS[this.panel()!] : 'ri-stack-line'));
  /** One short line on the tucked tab, where it helps. */
  panelStatus = computed(() => {
    if (this.panel() !== 'layers') return '';
    const on = this.layers().filter((l) => this.visible()[l.id]).length;
    return this.i18n.t('onMap', { n: this.layers().length, m: on });
  });
  /** An area or point is being drawn on the map for a panel. */
  drawingNow = signal(false);
  /** The loading bar shows only for requests that take a moment, so quick ones do not flicker. */
  showProgress = signal(false);
  /** The search result picked with the arrow keys. */
  activeResult = signal(-1);
  /** The card's height follows its content with an ease (wide screens). */
  cardHeight = signal<number | null>(null);
  cardResizing = signal(false);
  basemap = signal('');
  is3d = signal(false);
  zoom = signal(0);
  cursor = signal<[number, number] | null>(null);
  selection = signal<GisIdentify | null>(null);
  /** Drawn things under the click that say for themselves what they are: a planning case, a protected area, a parking place. */
  drawn = signal<GisDrawn[]>([]);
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
  /** What the card shows; a new value fades the new content in. */
  cardKey = computed(() => {
    if (this.identifying()) return 'loading';
    const w = this.ward();
    if (w) return `ward:${w.wardId}`;
    const s = this.selection();
    return s ? `at:${s.lng},${s.lat}` : '';
  });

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
  private openTimer = 0;
  private tuckTimer = 0;
  private progressTimer = 0;
  private resizingTimer = 0;
  private pointerInPanel = false;
  private panelHeld = false;
  private hoverQuery?: MediaQueryList;
  private hoverChange = () => this.canTuck.set(this.hoverScreen());
  private cardWatch?: ResizeObserver;

  /** The card's content, measured so the card can ease to its height. */
  @ViewChild('cardBody') set cardBodyRef(el: ElementRef<HTMLElement> | undefined) {
    this.cardWatch?.disconnect();
    this.cardWatch = undefined;
    if (!el) {
      this.cardHeight.set(null);
      return;
    }
    if (typeof ResizeObserver === 'undefined') return;
    const body = el.nativeElement;
    this.cardWatch = new ResizeObserver(() => {
      const card = body.parentElement;
      if (!card) return;
      const style = getComputedStyle(card);
      const h = Math.ceil(body.offsetHeight + parseFloat(style.paddingTop) + parseFloat(style.paddingBottom));
      if (this.cardHeight() === h) return;
      // the first size is taken as it is; after that the card eases, with its scrollbar held back until it settles
      if (this.cardHeight() != null) {
        this.cardResizing.set(true);
        clearTimeout(this.resizingTimer);
        this.resizingTimer = window.setTimeout(() => this.cardResizing.set(false), 320);
      }
      this.cardHeight.set(h);
    });
    this.cardWatch.observe(body);
  }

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
    effect(() => {
      const busy = this.loading();
      untracked(() => {
        clearTimeout(this.progressTimer);
        if (busy) this.progressTimer = window.setTimeout(() => this.showProgress.set(true), 180);
        else this.showProgress.set(false);
      });
    });
    // a new list of results starts with none picked
    effect(() => {
      this.results();
      untracked(() => this.activeResult.set(-1));
    });
    effect(() => {
      const panel = this.panel();
      untracked(() => {
        // what a panel drew on the map goes with it, whatever closed it
        if (panel !== 'drive' && panel !== 'vending') this.setDrawing(false);
        if (panel !== 'day' && panel !== 'visits') this.engine?.showTrail(null);
        // pins step aside while a route or visit lines are being read, and come back after
        this.layers().forEach((l) => this.engine?.setVisible(l.id, this.shown(l)));
      });
    });
  }

  /**
   * The space the panel and the card take over the map, measured from where they really are: beside the map on a wide screen,
   * over its lower part on a phone. A tucked panel and anything on its way out take none.
   */
  private measureInsets(): GisInsets {
    const host = this.host.nativeElement as HTMLElement;
    const out: GisInsets = { left: 0, right: 0, top: 0, bottom: 0 };
    const stage = host.querySelector('.gis-stage') as HTMLElement | null;
    if (!stage) return out;
    const s = stage.getBoundingClientRect();
    const wide = this.wideScreen();
    const bar = host.querySelector('.gis-command-bar') as HTMLElement | null;
    if (bar && wide) out.top = Math.max(0, bar.getBoundingClientRect().bottom - s.top);
    const panel = host.querySelector('.gis-panel:not(.gis-leave)') as HTMLElement | null;
    const card = host.querySelector('.gis-card:not(.gis-leave)') as HTMLElement | null;
    if (panel && !this.isTucked()) {
      const r = panel.getBoundingClientRect();
      if (wide) out.left = Math.max(0, r.right - s.left);
      else out.bottom = Math.max(out.bottom, s.bottom - r.top);
    }
    if (card) {
      const r = card.getBoundingClientRect();
      if (wide) out.right = Math.max(0, s.right - r.left);
      else out.bottom = Math.max(out.bottom, s.bottom - r.top);
    }
    return out;
  }

  /** Runs once the screen shows the latest state (a card just opened), so measurements and camera moves see it. */
  private afterRender(fn: () => void): void {
    afterNextRender(fn, { injector: this.injector });
  }

  /** The top bar's menu button opens and closes the panel here, as it opens the sidebar in the modules. */
  private navHandler = () => this.togglePanel(this.isCitizen() ? 'places' : 'layers');

  ngAfterViewInit(): void {
    window.addEventListener('urban:gis-nav', this.navHandler);
    this.hoverQuery = window.matchMedia?.(HOVER_SCREEN);
    this.hoverQuery?.addEventListener?.('change', this.hoverChange);
    this.start();
  }

  ngOnDestroy(): void {
    window.removeEventListener('urban:gis-nav', this.navHandler);
    this.hoverQuery?.removeEventListener?.('change', this.hoverChange);
    clearTimeout(this.openTimer);
    clearTimeout(this.tuckTimer);
    clearTimeout(this.progressTimer);
    clearTimeout(this.resizingTimer);
    this.cardWatch?.disconnect();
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
          // a citizen comes for their own places: show them first, open, on a phone too
          if (!this.focusRef) this.openPanel('places');
          this.gis.places().subscribe({ next: (pl) => this.places.set(pl), error: () => this.places.set({ linkEnabled: false, properties: [], focus: null }) });
        }
        this.engine?.destroy();
        this.engine = new GisMapEngine(this.mapEl.nativeElement, cfg.basemaps, cfg.focus || cfg.extent, {
          ready: () => {
            this.showBasemap();
            this.engine?.fit(cfg.focus || cfg.extent, 16, false);
            this.loadLayers();
          },
          click: (lng, lat, hits) => this.identify(lng, lat, hits),
          move: (lng, lat) => this.cursor.set([lng, lat]),
          view: (zoom) => this.zoom.set(zoom),
          describe: (layerId, props) => this.describe(layerId, props),
        });
        this.engine.setInsetSource(() => this.measureInsets());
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
        if (panel === 'drive' && this.config()?.canPlanDrive) this.openPanel('drive');
        if (panel === 'near' && this.config()?.canNearMe) this.openPanel('near');
        if (panel === 'day' && this.config()?.canDayPlan) this.openPanel('day');
        if (panel === 'visits' && this.config()?.canWatchVisits) this.openPanel('visits');
        if (panel === 'vending' && (this.config()?.canMapVending || this.config()?.canVendingHere)) this.openPanel('vending');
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

  /** The rail's buttons: open that panel; pressing the open one again closes it, and a tucked one opens again. */
  togglePanel(p: Exclude<Panel, null>): void {
    if (this.panel() === p && !this.isTucked()) this.panel.set(null);
    else this.openPanel(p);
    if (this.panel() && !this.wideScreen()) this.snapTo('panel', 'half');
  }

  openPanel(p: Exclude<Panel, null>): void {
    clearTimeout(this.tuckTimer);
    this.panel.set(p);
    this.tucked.set(false);
  }

  // ---- the panel tucking away (screens with a mouse) -------------------------------------------------------------------

  panelEnter(): void {
    this.pointerInPanel = true;
    clearTimeout(this.tuckTimer);
    if (this.isTucked()) {
      clearTimeout(this.openTimer);
      this.openTimer = window.setTimeout(() => this.tucked.set(false), OPEN_AFTER_MS);
    }
  }

  panelLeave(): void {
    this.pointerInPanel = false;
    clearTimeout(this.openTimer);
    this.tuckLater();
  }

  /** The tucked tab clicked, or reached with the keyboard: open at once. */
  untuck(): void {
    clearTimeout(this.openTimer);
    this.tucked.set(false);
  }

  panelFocusOut(): void {
    // typing finished elsewhere: the panel may tuck now that nothing holds it
    if (!this.pointerInPanel) this.tuckLater();
  }

  /** Tucks after a pause, if nothing holds the panel open by then. */
  private tuckLater(): void {
    clearTimeout(this.tuckTimer);
    if (!this.canTuck() || this.panelPinned() || !this.panel() || this.tucked()) return;
    this.tuckTimer = window.setTimeout(() => {
      if (this.mayTuck()) this.tucked.set(true);
    }, TUCK_AFTER_MS);
  }

  /** Never while the pointer is on it or pressed in it, while something in it is being typed in, while drawing, or with a dialog open. */
  private mayTuck(): boolean {
    if (!this.canTuck() || this.panelPinned() || !this.panel() || this.tucked()) return false;
    if (this.pointerInPanel || this.panelHeld || this.drawingNow() || this.importing()) return false;
    const panel = (this.host.nativeElement as HTMLElement).querySelector('.gis-panel');
    const active = document.activeElement as HTMLElement | null;
    return !(panel && active && panel.contains(active) && active.matches('input, select, textarea, [contenteditable="true"]'));
  }

  togglePanelPin(): void {
    this.panelPinned.update((v) => !v);
    this.store(PANEL_PIN_KEY, this.panelPinned() ? '1' : '0');
    if (this.panelPinned()) this.tucked.set(false);
  }

  toggleRailPin(): void {
    this.railPinned.update((v) => !v);
    this.store(RAIL_PIN_KEY, this.railPinned() ? '1' : '0');
  }

  panelHeldDown(): void {
    this.panelHeld = true;
  }

  @HostListener('document:pointerup')
  onPointerUp(): void {
    if (!this.panelHeld) return;
    this.panelHeld = false;
    if (!this.pointerInPanel) this.tuckLater();
  }

  /** A click outside the base map picker closes it. */
  @HostListener('document:pointerdown', ['$event'])
  onPointerDown(ev: PointerEvent): void {
    if (this.basemapOpen() && !(ev.target as Element | null)?.closest?.('.gis-basemaps')) this.basemapOpen.set(false);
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
    this.drawingNow.set(!!on);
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
    this.identify(item.lng, item.lat, [], false);
    this.afterRender(() => this.engine?.flyTo(item.lng, item.lat, 18));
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

  /** What is at a place. Clicked on the map, the card opens and the map moves just enough to keep the place in view. */
  private identify(lng: number, lat: number, hits: any[], nudge = true): void {
    // prefer the most specific thing clicked: a point, then a parcel or building, then a boundary
    const rank = (f: any) => (f.geometry?.type === 'Point' ? 0 : /parcel|footprint|my-property/.test(String(f.id)) ? 1 : 2);
    const hit = [...hits].sort((a, b) => rank(a) - rank(b))[0];
    this.searchOpen.set(false);
    this.basemapOpen.set(false);
    let at: [number, number] = [lng, lat];
    if (hit && hit.geometry?.type === 'Point') at = hit.geometry.coordinates as [number, number];
    this.drawn.set(drawnHere(hits, { lat: at[1], lng: at[0] }, this.i18n.code === 'te', (d) => this.i18n.date(d)));
    this.engine?.select(hit && rank(hit) < 2 ? hit.geometry : { type: 'Point', coordinates: at });
    this.ward.set(null);
    this.identifying.set(true);
    this.selection.set({ lat: at[1], lng: at[0], ward: null, property: null, connections: [], complaints: [], trades: [], suspects: [], vending: null, own: false });
    if (!this.wideScreen()) this.snapTo('card', 'half');
    if (nudge) {
      // a click on the map means the person has moved on from the panel
      clearTimeout(this.tuckTimer);
      if (this.mayTuck()) this.tucked.set(true);
      this.afterRender(() => this.engine?.ensureVisible(at[0], at[1]));
    }
    this.gis.identify(at[1], at[0]).subscribe({
      next: (r) => {
        this.identifying.set(false);
        if (!r.property && !r.connections.length && !r.trades?.length && !r.suspects?.length && !r.vending && !this.drawn().length && r.ward) {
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
    if (p.cluster) { // two layers' circles can stand side by side, so the tip says which this one counts
      const name = this.layers().find((l) => l.id === layerId)?.title;
      return { title: this.i18n.t('pointsHere', { n: p.point_count }), detail: [name, this.i18n.t('clickZoom')].filter(Boolean).join(' · ') };
    }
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
      case 'wtr-dmas':
        return { title: `${p.name}`, detail: p.lossPercent == null ? 'Water lost: not known yet' : `${p.lossPercent}% of the water is lost`, tone: p.band === 'HIGH' ? 'bad' : p.band === 'NEAR' ? 'warn' : p.band === 'GOOD' ? 'ok' : undefined };
      case 'wtr-pipes':
        return { title: p.name || p.assetNo, detail: [p.sizeMm ? `${p.sizeMm} mm` : '', String(p.material || '')].filter(Boolean).join(' · ') };
      case 'wtr-assets':
        return { title: p.name, detail: `${p.kindName} · ${p.status === 'WORKING' ? 'working' : 'not working'}`, tone: p.status === 'WORKING' ? 'ok' : 'bad' };
      case 'wtr-faults':
        return { title: p.faultNo || p.label, detail: String(p.kind || '').replace(/_/g, ' ').toLowerCase(), tone: 'bad' };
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
        return p.label || p.name ? { title: p.label || p.name, ...(p.kind && p.kind !== p.label ? { detail: p.kind } : p.layout && p.layout !== p.label ? { detail: p.layout } : {}) } : null;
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
    this.identify(item.lng, item.lat, [], false);
    // once the card shows, the place is centred in the part of the map it leaves visible
    const at: [number, number] = [item.lng, item.lat];
    this.afterRender(() => this.engine?.flyTo(at[0], at[1], 18));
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
      if (this.config()?.canMapVending) this.openPanel('vending');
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
    this.identify(p.lng, p.lat, [], false);
    this.engine?.select(p.geometry || { type: 'Point', coordinates: [p.lng, p.lat] });
    const box = p.geometry ? bboxOf(p.geometry) : null;
    this.afterRender(() => {
      if (box) this.engine?.fit(box, 18.5);
      else this.engine?.flyTo(p.lng, p.lat, 18);
    });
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

  /** Escape closes the nearest thing: the search results, the base map picker, the card, then the panel (tucked, or closed on a phone). */
  @HostListener('document:keydown.escape')
  onEscape(): void {
    if (this.importing()) return;
    if (this.searchOpen()) this.searchOpen.set(false);
    else if (this.basemapOpen()) this.basemapOpen.set(false);
    else if (this.cardOpen()) this.closeCard();
    else if (this.panel() && this.canTuck() && !this.panelPinned() && !this.tucked() && !this.drawingNow()) this.tucked.set(true);
    else if (this.panel() && !this.wideScreen()) this.panel.set(null);
  }

  /** Arrow keys move through the results; Enter opens the one picked, or the first. */
  onSearchKey(ev: KeyboardEvent): void {
    const n = this.results().length;
    if (!n || !this.searchOpen()) return;
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
      ev.preventDefault();
      const step = ev.key === 'ArrowDown' ? 1 : -1;
      this.activeResult.set((this.activeResult() + step + n) % n);
    } else if (ev.key === 'Enter') {
      const r = this.results()[Math.max(0, this.activeResult())];
      if (r && (r.lng != null || r.bbox || r.kind === 'ward')) {
        ev.preventDefault();
        this.choose(r);
      }
    }
  }

  coordText(): string {
    const c = this.cursor();
    return c ? `${c[1].toFixed(5)}° N, ${c[0].toFixed(5)}° E` : '';
  }


  wideScreen(): boolean {
    return typeof window !== 'undefined' && !!window.matchMedia?.('(min-width: 768px)').matches;
  }

  private hoverScreen(): boolean {
    return typeof window !== 'undefined' && !!window.matchMedia?.(HOVER_SCREEN).matches;
  }

  private stored(key: string): string | null {
    try {
      return localStorage.getItem(key);
    } catch {
      return null;
    }
  }

  private store(key: string, value: string): void {
    try {
      localStorage.setItem(key, value);
    } catch {
      /* storage blocked: the choice lasts for this visit */
    }
  }
}
