import {
  AttributionControl,
  GeoJSONSource,
  LngLatBounds,
  Map as MlMap,
  MapGeoJSONFeature,
  MapMouseEvent,
  Marker,
  Popup,
  ScaleControl,
  StyleSpecification,
  setWorkerUrl,
} from 'maplibre-gl';
import { GisBasemap, GisBBox, GisDrawShape, GisLayer, GisTone, GisTrail } from '../../core/models/gis.model';

/**
 * The one file that talks to MapLibre: the components only ask for layers, base maps, 2D/3D and where to look.
 *
 * Points are drawn as small pins with a symbol of what they are (a house for a property, a drop for a water connection, an
 * alert for a complaint, a shop front for a licensed trade, a form for an application), coloured by their state. The pins are drawn here on a canvas, so no icon files or font server are
 * needed. Points that crowd together when zoomed out gather into a numbered bubble; a click on it zooms in. Circles of
 * different layers that would cover each other stand side by side.
 */

const SELECT_SRC = 'gis-selection';
const DRAW_SRC = 'gis-draw';
const TRAIL_SRC = 'gis-trail';
/** The colours of a route and of visit lines, as the layer legends use them (api/v1/gis/registry.py). */
const TONES: Record<GisTone, string> = { ok: '#3d8d51', warn: '#d98a2b', bad: '#b23a2e', quiet: '#64748b', route: '#0e3a52' };
/** PUROJAS navy (--pj-navy): the chosen place and clusters. MapLibre paints cannot read CSS tokens. */
const SELECTED = '#0e3a52';
const PIN = 30; // css px
let cssLoaded = false;

/** The map's stylesheet and worker are built as separate files (angular.json) and fetched only when a map opens. */
function prepareLibrary(): void {
  if (!cssLoaded && !document.querySelector('link[data-maplibre]')) {
    const link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = new URL('maplibre.css', document.baseURI).href;
    link.setAttribute('data-maplibre', ''); // the small maps (shared/ui/mini-map) look for it too
    document.head.appendChild(link);
  }
  cssLoaded = true;
  setWorkerUrl(new URL('vendor/maplibre/maplibre-gl-worker.mjs', document.baseURI).href);
}

/** Pixels of the map covered by floating panels, on each side. */
export interface GisInsets {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

/** A numbered circle standing for points of one layer that crowd together. */
interface Bubble {
  key: string;
  layer: string;
  cluster: number;
  at: [number, number];
  count: number;
  size: number;
  marker: Marker;
}

/** Where a covered bubble may move to, in degrees: right, below, left, above, then the corners. */
const SPREAD = [0, 90, 180, 270, 45, 135, 315, 225].map((d) => (d * Math.PI) / 180);

export interface EngineEvents {
  ready: () => void;
  click: (lng: number, lat: number, hits: MapGeoJSONFeature[]) => void;
  move: (lng: number, lat: number) => void;
  view: (zoom: number, pitch: number) => void;
  /** Words for the hover tip: what the feature is, and its state in plain language. */
  describe: (layerId: string, props: any) => { title: string; detail?: string; tone?: string } | null;
}

export class GisMapEngine {
  private map: MlMap;
  private layerIds = new globalThis.Map<string, string[]>();
  private layerOf = new globalThis.Map<string, string>(); // map layer id -> our layer id
  private labelMarkers = new globalThis.Map<string, Marker[]>();
  private bubbles = new globalThis.Map<string, Bubble>();
  /** The zoom, angle and bubbles the places were last worked out for. */
  private bubbleLayout = '';
  private clustered = new globalThis.Map<string, { colour: string; minZoom: number }>();
  private pulsing = new Set<string>();
  private visible = new globalThis.Map<string, boolean>();
  private images = new Set<string>();
  private tip = new Popup({ closeButton: false, closeOnClick: false, className: 'gis-tip', offset: 16, maxWidth: '260px' });
  private hovered: { src: string; id: string | number } | null = null;
  /** The feature the tip describes: its words are rebuilt only when this changes, and it follows the pointer otherwise. */
  private tipKey = '';
  private tipAt: { lng: number; lat: number } | null = null;
  private tipTimer = 0;
  /** Pointer movements are handled once per frame, with the latest position. */
  private lastPointer: MapMouseEvent | null = null;
  private pointerFrame = 0;
  /** While the map is being dragged, zoomed or flown, there is no hover tip. */
  private moving = false;
  private canHover = typeof window !== 'undefined' && !!window.matchMedia?.('(hover: hover)').matches;
  /** The map follows its box's size (a pinned menu, full screen) without waiting for the window to change. */
  private resizeWatch?: ResizeObserver;
  private resizeFrame = 0;
  private pulseFrame = 0;
  private ready = false;
  /** An area being drawn corner by corner; while it is, a click adds a corner instead of asking what is there. */
  private drawing: { shape: GisDrawShape; points: [number, number][]; changed: (points: [number, number][]) => void } | null = null;
  /** The space floating panels take over the map, measured when a camera move needs it. */
  private insetSource: () => GisInsets = () => ({ left: 0, right: 0, top: 0, bottom: 0 });
  /** Lines and fills drawn in a dark colour, which a dark map would swallow: their colour for each look. */
  private darkable = new globalThis.Map<string, { prop: 'line-color' | 'fill-color'; light: string }>();
  private dark = false;

  constructor(
    container: HTMLElement,
    basemaps: GisBasemap[],
    extent: GisBBox | null,
    private events: EngineEvents,
  ) {
    prepareLibrary();
    const style: StyleSpecification = { version: 8, sources: {}, layers: [] };
    basemaps.forEach((b, i) => {
      style.sources[`bm-${b.id}`] = { type: 'raster', tiles: b.tiles, tileSize: 256, attribution: b.attribution, maxzoom: b.maxZoom };
      style.layers.push({ id: `bm-${b.id}`, type: 'raster', source: `bm-${b.id}`, layout: { visibility: i === 0 ? 'visible' : 'none' },
        // a muted map: little colour, lifted shadows, softer contrast
        ...(b.muted ? { paint: { 'raster-saturation': -0.88, 'raster-brightness-min': 0.22, 'raster-contrast': -0.18 } } : {}),
        // a dark map from a light one: light and dark swapped, the colours turned back round (water stays blue), toned down
        ...(b.invert ? { paint: { 'raster-brightness-min': 0.92, 'raster-brightness-max': 0.06, 'raster-hue-rotate': 180,
          'raster-saturation': -0.65, 'raster-contrast': 0.08 } } : {}) });
    });
    style.sources[SELECT_SRC] = { type: 'geojson', data: { type: 'FeatureCollection', features: [] } };
    this.map = new MlMap({
      container,
      style,
      bounds: extent ?? undefined,
      fitBoundsOptions: { padding: 40 },
      center: extent ? undefined : [0, 20],
      zoom: extent ? undefined : 1.5,
      maxPitch: 70,
      attributionControl: false,
      dragRotate: true,
    });
    this.map.addControl(new AttributionControl({ compact: true }), 'bottom-right');
    this.map.addControl(new ScaleControl({ unit: 'metric', maxWidth: 100 }), 'bottom-right');
    // layers can go on as soon as the style is in; 'load' also waits for every base-map tile, which a slow line makes late
    const ready = () => {
      if (this.ready) return;
      this.ready = true;
      this.events.ready();
    };
    this.map.once('style.load', ready);
    this.map.once('load', ready);
    this.map.on('moveend', () => this.events.view(this.map.getZoom(), this.map.getPitch()));
    this.map.on('render', () => this.renderBubbles());
    this.map.on('idle', () => this.renderBubbles()); // data that arrives last may be drawn before it can be counted
    this.map.on('click', (e) => {
      if (this.drawing) {
        const at: [number, number] = [e.lngLat.lng, e.lngLat.lat];
        this.drawing.points = this.drawing.shape === 'point' ? [at] : [...this.drawing.points, at];
        this.drawArea(this.drawing.points);
        this.drawing.changed(this.drawing.points);
        return;
      }
      const bubble = this.bubbleAt(e);
      if (bubble) {
        this.zoomIntoBubble(bubble);
        return;
      }
      const layers = this.interactiveLayers();
      const hits = layers.length ? this.map.queryRenderedFeatures(e.point, { layers }) : [];
      this.events.click(e.lngLat.lng, e.lngLat.lat, hits);
    });
    this.map.on('movestart', () => {
      this.moving = true;
      this.hover([], null);
    });
    this.map.on('moveend', () => (this.moving = false));
    this.map.on('mousemove', (e) => {
      this.lastPointer = e;
      if (!this.pointerFrame) this.pointerFrame = requestAnimationFrame(() => this.pointerMoved());
    });
    this.map.on('mouseout', () => {
      cancelAnimationFrame(this.pointerFrame);
      this.pointerFrame = 0;
      this.lastPointer = null;
      this.hover([], null);
    });
    if (typeof ResizeObserver !== 'undefined') {
      this.resizeWatch = new ResizeObserver(() => {
        cancelAnimationFrame(this.resizeFrame);
        this.resizeFrame = requestAnimationFrame(() => this.map.resize());
      });
      this.resizeWatch.observe(container);
    }
  }

  /** The latest pointer position, once per frame: the coordinates, the cursor, and what is under it. */
  private pointerMoved(): void {
    this.pointerFrame = 0;
    const e = this.lastPointer;
    if (!e) return;
    this.events.move(e.lngLat.lng, e.lngLat.lat);
    if (this.drawing) {
      this.map.getCanvas().style.cursor = 'crosshair';
      return;
    }
    const bubble = this.bubbleAt(e);
    const layers = bubble ? [] : this.interactiveLayers(); // over a bubble, what lies under it is not pointed at
    const hits = layers.length ? this.map.queryRenderedFeatures(e.point, { layers }) : [];
    this.map.getCanvas().style.cursor = hits.length ? 'pointer' : '';
    this.hover(this.moving ? [] : hits, this.moving ? null : e.lngLat, bubble);
  }

  get isReady(): boolean {
    return this.ready;
  }

  zoom(): number {
    return this.map.getZoom();
  }

  /** Adds (or refreshes) a layer's data; the first time, also its drawing rules. Polygons go below points. */
  setLayerData(layer: GisLayer, data: any, visible: boolean): void {
    const src = `L-${layer.id}`;
    const existing = this.map.getSource(src) as GeoJSONSource | undefined;
    if (existing) {
      existing.setData(data);
    } else {
      const cluster = !!layer.style.cluster && layer.geometry === 'point';
      if (cluster) this.clustered.set(layer.id, { colour: layer.style.cluster || SELECTED, minZoom: layer.minZoom || 0 });
      this.map.addSource(src, { type: 'geojson', data, promoteId: 'id', ...(cluster ? { cluster: true, clusterMaxZoom: 14, clusterRadius: 48 } : {}) });
      this.addDrawing(layer, src);
    }
    this.renderLabels(layer, data);
    this.setVisible(layer.id, visible);
  }

  setVisible(id: string, on: boolean): void {
    this.visible.set(id, on);
    for (const lid of this.layerIds.get(id) || []) {
      if (this.map.getLayer(lid)) this.map.setLayoutProperty(lid, 'visibility', on ? 'visible' : 'none');
    }
    for (const m of this.labelMarkers.get(id) || []) m.getElement().style.display = on ? '' : 'none';
    this.bubbleLayout = '';
    this.renderBubbles();
    this.runPulse();
  }

  setBasemap(id: string, all: GisBasemap[]): void {
    for (const b of all) {
      if (this.map.getLayer(`bm-${b.id}`)) this.map.setLayoutProperty(`bm-${b.id}`, 'visibility', b.id === id ? 'visible' : 'none');
    }
  }

  set3d(on: boolean): void {
    this.map.easeTo({ pitch: on ? 55 : 0, bearing: on ? -17 : 0, duration: 700 });
  }

  fit(box: GisBBox | null, maxZoom = 17, animate = true): void {
    if (!box) return;
    this.map.fitBounds(new LngLatBounds([box[0], box[1]], [box[2], box[3]]), { padding: this.padding(60), maxZoom, duration: animate ? 800 : 0 });
  }

  flyTo(lng: number, lat: number, zoom = 17.5): void {
    this.map.flyTo({ center: [lng, lat], zoom: Math.max(zoom, this.map.getZoom()), duration: 900, padding: this.padding() });
  }

  zoomBy(delta: number): void {
    this.map.easeTo({ zoom: this.map.getZoom() + delta, duration: 250 });
  }

  resetNorth(): void {
    this.map.easeTo({ bearing: 0, duration: 400 });
  }

  resize(): void {
    this.map.resize();
  }

  /**
   * Where to measure the space panels take over the map, so zooming to a place centres it in the part that is still visible.
   * It is measured at each camera move (changing the padding on its own would cut a fly-to short).
   */
  setInsetSource(source: () => GisInsets): void {
    this.insetSource = source;
  }

  private padding(extra = 0) {
    const i = this.insetSource();
    return { top: i.top + extra, bottom: i.bottom + extra, left: i.left + extra, right: i.right + extra };
  }

  /** If a place sits under a panel or the card, the map moves just enough to bring it into the clear part; otherwise it stays. */
  ensureVisible(lng: number, lat: number): void {
    const p = this.map.project([lng, lat]);
    const box = this.map.getContainer();
    const i = this.insetSource();
    const m = 32;
    const minX = i.left + m, maxX = box.clientWidth - i.right - m, minY = i.top + m, maxY = box.clientHeight - i.bottom - m;
    if (minX >= maxX || minY >= maxY) return;
    const dx = p.x < minX ? p.x - minX : p.x > maxX ? p.x - maxX : 0;
    const dy = p.y < minY ? p.y - minY : p.y > maxY ? p.y - maxY : 0;
    if (dx || dy) this.map.panBy([dx, dy], { duration: 320 });
  }

  /** Outlines the chosen place (a feature, or a point) so it stands out whatever layer it came from. */
  select(geometry: any | null): void {
    const src = this.map.getSource(SELECT_SRC) as GeoJSONSource | undefined;
    if (!src) return;
    src.setData({ type: 'FeatureCollection', features: geometry ? [{ type: 'Feature', geometry, properties: {} }] : [] });
    if (!this.map.getLayer('sel-line')) {
      const poly: any = ['any', ['==', ['geometry-type'], 'Polygon'], ['==', ['geometry-type'], 'MultiPolygon']];
      this.map.addLayer({ id: 'sel-fill', type: 'fill', source: SELECT_SRC, filter: poly, paint: { 'fill-color': SELECTED, 'fill-opacity': 0.16 } });
      this.map.addLayer({ id: 'sel-case', type: 'line', source: SELECT_SRC, filter: poly, paint: { 'line-color': '#ffffff', 'line-width': 6 } });
      this.map.addLayer({ id: 'sel-line', type: 'line', source: SELECT_SRC, filter: poly, paint: { 'line-color': SELECTED, 'line-width': 3 } });
      this.map.addLayer({ id: 'sel-point', type: 'circle', source: SELECT_SRC, filter: ['==', ['geometry-type'], 'Point'],
        paint: { 'circle-radius': 20, 'circle-color': 'rgba(14, 58, 82, 0.16)', 'circle-stroke-color': SELECTED, 'circle-stroke-width': 3 } });
    } else {
      ['sel-fill', 'sel-case', 'sel-line', 'sel-point'].forEach((id) => this.map.moveLayer(id));
    }
  }

  // ---- drawing an area ----------------------------------------------------------------------------------------------

  /** Starts an area, a line or a single point: each click is a corner (or the point), and `changed` hears them so far. */
  startDraw(changed: (points: [number, number][]) => void, shape: GisDrawShape = 'area'): void {
    this.drawing = { shape, points: [], changed };
    this.tip.remove();
    this.map.doubleClickZoom.disable();
    this.map.getCanvas().style.cursor = 'crosshair';
    this.drawArea([]);
  }

  undoDraw(): void {
    if (!this.drawing) return;
    this.drawing.points = this.drawing.points.slice(0, -1);
    this.drawArea(this.drawing.points);
    this.drawing.changed(this.drawing.points);
  }

  /** Ends drawing and takes the area off the map. */
  stopDraw(): void {
    if (!this.drawing) return;
    this.drawing = null;
    this.map.doubleClickZoom.enable();
    this.map.getCanvas().style.cursor = '';
    this.drawArea([]);
  }

  /** The middle of the map, for "what is near here" without the device's position. */
  centre(): [number, number] {
    const c = this.map.getCenter();
    return [c.lng, c.lat];
  }

  private drawArea(points: [number, number][]): void {
    if (!this.ready) return;
    const features: any[] = points.map((p) => ({ type: 'Feature', properties: {}, geometry: { type: 'Point', coordinates: p } }));
    if (points.length >= 3 && this.drawing?.shape !== 'line') {
      features.push({ type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [[...points, points[0]]] } });
    } else if (points.length >= 2) {
      features.push({ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: points } });
    }
    const data: any = { type: 'FeatureCollection', features };
    const src = this.map.getSource(DRAW_SRC) as GeoJSONSource | undefined;
    if (src) {
      src.setData(data);
      ['draw-fill', 'draw-line', 'draw-point'].forEach((id) => this.map.moveLayer(id));
      return;
    }
    this.map.addSource(DRAW_SRC, { type: 'geojson', data });
    this.map.addLayer({ id: 'draw-fill', type: 'fill', source: DRAW_SRC, filter: ['==', ['geometry-type'], 'Polygon'],
      paint: { 'fill-color': SELECTED, 'fill-opacity': 0.14 } });
    this.map.addLayer({ id: 'draw-line', type: 'line', source: DRAW_SRC, filter: ['!=', ['geometry-type'], 'Point'],
      paint: { 'line-color': SELECTED, 'line-width': 2.5, 'line-dasharray': [2, 1.5] } });
    this.map.addLayer({ id: 'draw-point', type: 'circle', source: DRAW_SRC, filter: ['==', ['geometry-type'], 'Point'],
      paint: { 'circle-radius': 5, 'circle-color': '#ffffff', 'circle-stroke-color': SELECTED, 'circle-stroke-width': 3 } });
  }

  // ---- a panel's own drawing: an inspector's route, or visits against their shops --------------------------------------

  private trailMarkers: Marker[] = [];

  /** Draws a panel's lines and points over the layers, replacing what it drew before; null clears them. */
  showTrail(trail: GisTrail | null): void {
    this.trailMarkers.forEach((m) => m.remove());
    this.trailMarkers = [];
    if (!this.ready) return;
    const features: any[] = [];
    for (const l of trail?.lines ?? []) {
      features.push({ type: 'Feature', properties: { colour: TONES[l.tone] }, geometry: { type: 'LineString', coordinates: l.path } });
    }
    for (const p of trail?.points ?? []) {
      if (p.label) {
        const el = document.createElement('div');
        el.className = `gis-trail-stop ${p.tone}`;
        el.textContent = p.label;
        this.trailMarkers.push(new Marker({ element: el }).setLngLat(p.at).addTo(this.map));
      } else {
        features.push({ type: 'Feature', properties: { colour: TONES[p.tone] }, geometry: { type: 'Point', coordinates: p.at } });
      }
    }
    const data: any = { type: 'FeatureCollection', features };
    const src = this.map.getSource(TRAIL_SRC) as GeoJSONSource | undefined;
    if (src) {
      src.setData(data);
      ['trail-line', 'trail-point'].forEach((id) => this.map.moveLayer(id));
      return;
    }
    if (!trail) return;
    this.map.addSource(TRAIL_SRC, { type: 'geojson', data });
    this.map.addLayer({ id: 'trail-line', type: 'line', source: TRAIL_SRC, filter: ['==', ['geometry-type'], 'LineString'],
      paint: { 'line-color': ['get', 'colour'], 'line-width': 3, 'line-opacity': 0.85 } });
    this.map.addLayer({ id: 'trail-point', type: 'circle', source: TRAIL_SRC, filter: ['==', ['geometry-type'], 'Point'],
      paint: { 'circle-radius': 7, 'circle-color': ['get', 'colour'], 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 3 } });
  }

  /** Brings a set of points into view. */
  fitPoints(points: [number, number][], maxZoom = 17): void {
    if (!points.length) return;
    this.fit([Math.min(...points.map((p) => p[0])), Math.min(...points.map((p) => p[1])), Math.max(...points.map((p) => p[0])),
      Math.max(...points.map((p) => p[1]))], maxZoom);
  }

  destroy(): void {
    this.trailMarkers.forEach((m) => m.remove());
    cancelAnimationFrame(this.pulseFrame);
    cancelAnimationFrame(this.pointerFrame);
    cancelAnimationFrame(this.resizeFrame);
    this.resizeWatch?.disconnect();
    this.hideTip();
    this.labelMarkers.forEach((list) => list.forEach((m) => m.remove()));
    this.bubbles.forEach((b) => b.marker.remove());
    this.map.remove();
  }

  // ---- drawing ------------------------------------------------------------------------------------------------------

  private interactiveLayers(): string[] {
    const out: string[] = [];
    this.layerIds.forEach((ids, layer) => {
      if (this.visible.get(layer) !== false) out.push(...ids.filter((id) => this.map.getLayer(id) && !id.endsWith('-pulse')));
    });
    return out;
  }

  private colour(layer: GisLayer): any {
    const s = layer.style;
    if (s.by && s.colors) {
      const pairs = Object.entries(s.colors).flat();
      return ['match', ['get', s.by], ...pairs, s.color || '#64748b'];
    }
    return s.color || '#2563eb';
  }

  /** The icon for each state of a point layer, made once per shape and colour. */
  private iconExpression(layer: GisLayer): any {
    const s = layer.style;
    const shape = s.icon || 'dot';
    const name = (c: string) => {
      const id = `pin-${shape}-${c.replace('#', '')}`;
      if (!this.images.has(id)) {
        this.map.addImage(id, drawPin(shape, c), { pixelRatio: 2 });
        this.images.add(id);
      }
      return id;
    };
    if (s.by && s.colors) {
      const pairs = Object.entries(s.colors).flatMap(([k, c]) => [k, name(c)]);
      return ['match', ['get', s.by], ...pairs, name(s.color || '#64748b')];
    }
    return name(s.color || '#2563eb');
  }

  /** The first point layer already on the map, so new polygons slide in underneath every point layer. */
  private firstPointLayer(): string | undefined {
    for (const [, ids] of this.layerIds) {
      const pt = ids.find((id) => /-(icon|circle|pulse)$/.test(id));
      if (pt) return pt;
    }
    return undefined;
  }

  private track(layer: GisLayer, ids: string[]): void {
    this.layerIds.set(layer.id, ids);
    ids.forEach((id) => this.layerOf.set(id, layer.id));
    for (const id of ids) {
      const l = this.map.getLayer(id);
      const prop: 'line-color' | 'fill-color' | null = l?.type === 'line' ? 'line-color' : l?.type === 'fill' ? 'fill-color' : null;
      const colour = prop ? this.map.getPaintProperty(id, prop) : null;
      if (prop && typeof colour === 'string' && isDark(colour)) this.darkable.set(id, { prop, light: colour });
    }
    if (this.dark) this.setTheme(true);
  }

  /** The dark look: dark outlines (ward and zone boundaries) turn light so they still show on the dark map. */
  setTheme(dark: boolean): void {
    this.dark = dark;
    for (const [id, c] of this.darkable) {
      if (this.map.getLayer(id)) this.map.setPaintProperty(id, c.prop, dark ? '#c7d2fe' : c.light);
    }
  }

  private addDrawing(layer: GisLayer, src: string): void {
    const s = layer.style;
    const colour = this.colour(layer);
    const ids: string[] = [];
    const minzoom = layer.minZoom || 0;
    const polygons: any = ['any', ['==', ['geometry-type'], 'Polygon'], ['==', ['geometry-type'], 'MultiPolygon']];
    const points: any = ['==', ['geometry-type'], 'Point'];
    const below = this.firstPointLayer();
    const hoverable = (base: number, raised: number): any => ['case', ['boolean', ['feature-state', 'hover'], false], raised, base];

    if (s.type === 'fill') {
      this.map.addLayer({ id: `${layer.id}-fill`, type: 'fill', source: src, minzoom, filter: polygons,
        paint: { 'fill-color': colour, 'fill-opacity': hoverable(s.opacity ?? 0.35, Math.min(0.75, (s.opacity ?? 0.35) + 0.12)) } }, below);
      // an outline that is only approximate is dashed, where the layer asks for it
      const exact: any = s.dashApproximate ? ['all', polygons, ['!=', ['get', 'approximate'], true]] : polygons;
      this.map.addLayer({ id: `${layer.id}-line`, type: 'line', source: src, minzoom, filter: exact,
        paint: { 'line-color': s.outline || colour, 'line-width': hoverable(s.width ?? 1, (s.width ?? 1) + 1.2) } }, below);
      ids.push(`${layer.id}-fill`, `${layer.id}-line`);
      if (s.dashApproximate) {
        this.map.addLayer({ id: `${layer.id}-dash`, type: 'line', source: src, minzoom, filter: ['all', polygons, ['==', ['get', 'approximate'], true]],
          paint: { 'line-color': s.outline || colour, 'line-width': s.width ?? 1, 'line-dasharray': [2, 1.5] } }, below);
        ids.push(`${layer.id}-dash`);
      }
      if (s.radius) {
        // a citizen's property with no outline yet is a point
        this.map.addLayer({ id: `${layer.id}-icon`, type: 'symbol', source: src, minzoom, filter: points,
          layout: { 'icon-image': this.iconExpression({ ...layer, style: { ...s, icon: 'house' } }), 'icon-allow-overlap': true, 'icon-anchor': 'bottom' } });
        ids.push(`${layer.id}-icon`);
      }
    } else if (s.type === 'line') {
      const exact: any = s.dashApproximate ? ['!=', ['get', 'approximate'], true] : null;
      this.map.addLayer({ id: `${layer.id}-line`, type: 'line', source: src, minzoom, ...(exact ? { filter: exact } : {}),
        paint: { 'line-color': colour, 'line-width': s.width ?? 1.5, ...(s.dash ? { 'line-dasharray': s.dash } : {}) } }, below);
      ids.push(`${layer.id}-line`);
      if (s.dashApproximate) {
        this.map.addLayer({ id: `${layer.id}-dash`, type: 'line', source: src, minzoom, filter: ['==', ['get', 'approximate'], true],
          paint: { 'line-color': colour, 'line-width': s.width ?? 1.5, 'line-dasharray': [1.5, 1] } }, below);
        ids.push(`${layer.id}-dash`);
      }
    } else if (s.type === 'extrusion') {
      this.map.addLayer({ id: `${layer.id}-extrusion`, type: 'fill-extrusion', source: src, minzoom, filter: polygons,
        paint: { 'fill-extrusion-color': colour, 'fill-extrusion-height': ['coalesce', ['get', s.height || 'heightM'], 3],
          'fill-extrusion-opacity': s.opacity ?? 0.85 } }, below);
      ids.push(`${layer.id}-extrusion`);
    } else {
      const single: any = ['!', ['has', 'point_count']];
      if (s.pulse && s.by) {
        // things past their deadline breathe, so they are noticed without shouting
        this.map.addLayer({ id: `${layer.id}-pulse`, type: 'circle', source: src, minzoom, filter: ['all', single, ['==', ['get', s.by], s.pulse]],
          paint: { 'circle-radius': 14, 'circle-color': s.colors?.[s.pulse] || '#b23a2e', 'circle-opacity': 0.25, 'circle-translate': [0, -13] } });
        ids.push(`${layer.id}-pulse`);
        this.pulsing.add(`${layer.id}-pulse`);
      }
      if (s.dot) {
        this.map.addLayer({ id: `${layer.id}-circle`, type: 'circle', source: src, minzoom, filter: single,
          paint: { 'circle-color': colour, 'circle-radius': ['interpolate', ['linear'], ['zoom'], 15, 2.5, 18, 6, 20, 9],
            'circle-stroke-color': s.outline || '#ffffff', 'circle-stroke-width': 1.5 } });
        ids.push(`${layer.id}-circle`);
        this.track(layer, ids);
        return;
      }
      this.map.addLayer({ id: `${layer.id}-icon`, type: 'symbol', source: src, minzoom, filter: single,
        layout: {
          'icon-image': this.iconExpression(layer),
          'icon-size': ['interpolate', ['linear'], ['zoom'], 11, 0.6, 15, 0.85, 18, 1],
          'icon-allow-overlap': true, 'icon-anchor': 'bottom',
        } });
      ids.push(`${layer.id}-icon`);
    }
    this.track(layer, ids);
  }

  // ---- hover tip ----------------------------------------------------------------------------------------------------

  private hover(hits: MapGeoJSONFeature[], at: { lng: number; lat: number } | null, bubble?: Bubble): void {
    const rank = (f: MapGeoJSONFeature) => (f.geometry?.type === 'Point' ? 0 : f.layer.type === 'fill-extrusion' ? 1 : /parcel|my-property/.test(String(f.id)) ? 1 : 2);
    const top = [...hits].sort((a, b) => rank(a) - rank(b))[0];
    const key = top && top.id != null ? { src: top.source, id: top.id } : null;
    if (this.hovered && (!key || key.src !== this.hovered.src || key.id !== this.hovered.id)) {
      this.map.setFeatureState({ source: this.hovered.src, id: this.hovered.id }, { hover: false });
      this.hovered = null;
    }
    if (key && !this.hovered) {
      this.map.setFeatureState({ source: key.src, id: key.id }, { hover: true });
      this.hovered = key;
    }
    if ((!top && !bubble) || !at || !this.canHover) {
      this.hideTip();
      return;
    }
    const props = top?.properties || {};
    const tipKey = bubble ? `bubble:${bubble.key}:${bubble.count}`
      : `${top.layer.id}:${top.id ?? props['id'] ?? props['ref'] ?? props['upin'] ?? props['name'] ?? ''}`;
    this.tipAt = at;
    if (tipKey !== this.tipKey) {
      const words = bubble
        ? this.events.describe(bubble.layer, { cluster: true, point_count: bubble.count }) ?? { title: `${bubble.count}` }
        : this.events.describe(this.layerOf.get(top.layer.id) || '', props);
      if (!words) {
        this.hideTip();
        return;
      }
      this.tipKey = tipKey;
      const el = document.createElement('div');
      const title = document.createElement('b');
      title.textContent = words.title;
      el.appendChild(title);
      if (words.detail) {
        const d = document.createElement('span');
        d.className = `gis-tip-detail ${words.tone || ''}`;
        d.textContent = words.detail;
        el.appendChild(d);
      }
      this.tip.setDOMContent(el);
      // the first tip waits a moment, so passing over the map does not flash tips; moving from one feature to the next does not wait
      if (!this.tip.isOpen() && !this.tipTimer) {
        this.tipTimer = window.setTimeout(() => {
          this.tipTimer = 0;
          if (this.tipKey && this.tipAt) this.tip.setLngLat(this.tipAt).addTo(this.map);
        }, 120);
      }
    }
    if (this.tip.isOpen()) this.tip.setLngLat(at);
  }

  private hideTip(): void {
    clearTimeout(this.tipTimer);
    this.tipTimer = 0;
    this.tipKey = '';
    this.tipAt = null;
    this.tip.remove();
  }

  // ---- bubbles ------------------------------------------------------------------------------------------------------

  private bubbleAt(e: MapMouseEvent): Bubble | undefined {
    const el = (e.originalEvent.target as Element | null)?.closest?.<HTMLElement>('.gis-bubble');
    return el ? this.bubbles.get(el.dataset['key'] || '') : undefined;
  }

  private async zoomIntoBubble(b: Bubble): Promise<void> {
    const src = this.map.getSource(`L-${b.layer}`) as GeoJSONSource;
    const zoom = await src.getClusterExpansionZoom(b.cluster);
    this.map.easeTo({ center: b.at, zoom: zoom + 0.3, duration: 500 });
  }

  /**
   * The numbered circles. Each is one HTML element holding its own number (no font server is needed for map text), so a
   * number can never print over another circle's.
   */
  private renderBubbles(): void {
    if (!this.ready) return;
    const zoom = this.map.getZoom();
    const seen = new Set<string>();
    for (const [id, look] of this.clustered) {
      const src = `L-${id}`;
      if (this.visible.get(id) === false || zoom < look.minZoom || !this.map.getSource(src)) continue;
      if (!this.map.isSourceLoaded(src)) {
        // the circles already there stay until the new ones can be counted, so they do not blink while zooming
        this.bubbles.forEach((b) => b.layer === id && seen.add(b.key));
        continue;
      }
      for (const f of this.map.querySourceFeatures(src, { filter: ['has', 'point_count'] })) {
        const cluster = f.properties['cluster_id'];
        const key = `${id}:${cluster}`;
        if (seen.has(key)) continue;
        seen.add(key);
        const count = Number(f.properties['point_count']);
        const at = (f.geometry as any).coordinates as [number, number];
        const was = this.bubbles.get(key);
        if (was && was.count === count && was.at[0] === at[0] && was.at[1] === at[1]) continue;
        was?.marker.remove();
        const size = count < 10 ? 36 : count < 50 ? 42 : 50;
        const el = document.createElement('div');
        el.className = 'gis-bubble';
        el.dataset['key'] = key;
        el.style.setProperty('--bubble', look.colour);
        el.style.width = el.style.height = `${size}px`;
        el.textContent = String(f.properties['point_count_abbreviated'] ?? count);
        const marker = new Marker({ element: el }).setLngLat(at).addTo(this.map);
        this.bubbles.set(key, { key, layer: id, cluster, at, count, size, marker });
        this.bubbleLayout = '';
      }
    }
    for (const [key, b] of this.bubbles) {
      if (!seen.has(key)) {
        b.marker.remove();
        this.bubbles.delete(key);
        this.bubbleLayout = '';
      }
    }
    this.spreadBubbles();
  }

  /**
   * Each layer counts its own points, so two layers' circles often land on the same street. The bigger one keeps its place
   * and the one it would cover stands beside it.
   */
  private spreadBubbles(): void {
    const view = `${this.map.getZoom().toFixed(2)}:${this.map.getBearing().toFixed(0)}:${this.map.getPitch().toFixed(0)}`;
    if (view === this.bubbleLayout) return; // moving the map sideways keeps every circle where it stands next to the others
    this.bubbleLayout = view;
    const placed: { x: number; y: number; r: number }[] = [];
    // a circle that has to move also keeps off the ward names
    const base = this.map.getContainer().getBoundingClientRect();
    const names = [...this.labelMarkers].filter(([id]) => this.visible.get(id) !== false)
      .flatMap(([id, list]) => list.map((m) => ({ id, el: m.getElement(), box: m.getElement().getBoundingClientRect() })))
      .sort((a, b) => Number(b.id === 'wards') - Number(a.id === 'wards'))
      .reduce<DOMRect[]>((kept, { el, box }) => {
        // two names on one spot read as neither: the second waits until zooming in makes room, and a ward's name goes first
        const room = !kept.some((k) => box.left < k.right && box.right > k.left && box.top < k.bottom && box.bottom > k.top);
        el.style.visibility = room ? '' : 'hidden';
        return room ? [...kept, box] : kept;
      }, []);
    const onName = (x: number, y: number, r: number) => names.some((n) =>
      Math.hypot(x - Math.max(n.left - base.left, Math.min(x, n.right - base.left)), y - Math.max(n.top - base.top, Math.min(y, n.bottom - base.top))) < r);
    for (const b of [...this.bubbles.values()].sort((a, c) => c.count - a.count || a.key.localeCompare(c.key))) {
      const p = this.map.project(b.at);
      const r = b.size / 2;
      const free = (x: number, y: number) => placed.every((o) => Math.hypot(o.x - x, o.y - y) >= o.r + r + 1);
      let dx = 0;
      let dy = 0;
      if (!free(p.x, p.y)) {
        search: for (let d = 6; d <= 120; d += 6) {
          for (const a of SPREAD) {
            const x = Math.cos(a) * d;
            const y = Math.sin(a) * d;
            if (free(p.x + x, p.y + y) && !onName(p.x + x, p.y + y, r)) {
              dx = x;
              dy = y;
              break search;
            }
          }
        }
      }
      placed.push({ x: p.x + dx, y: p.y + dy, r });
      b.marker.setOffset([Math.round(dx), Math.round(dy)]);
    }
  }

  private runPulse(): void {
    cancelAnimationFrame(this.pulseFrame);
    const active = [...this.pulsing].filter((id) => this.visible.get(this.layerOf.get(id) || '') !== false && this.map.getLayer(id));
    if (!active.length || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
    const step = (t: number) => {
      const k = (t % 1600) / 1600;
      for (const id of active) {
        if (!this.map.getLayer(id)) continue;
        this.map.setPaintProperty(id, 'circle-radius', 12 + 14 * k);
        this.map.setPaintProperty(id, 'circle-opacity', 0.35 * (1 - k));
      }
      this.pulseFrame = requestAnimationFrame(step);
    };
    this.pulseFrame = requestAnimationFrame(step);
  }

  // ---- labels -------------------------------------------------------------------------------------------------------

  /**
   * Names on the map (ward numbers, a citizen's home) as small HTML tags: a handful per layer, so no font server is needed for
   * map text.
   */
  private renderLabels(layer: GisLayer, data: any): void {
    (this.labelMarkers.get(layer.id) || []).forEach((m) => m.remove());
    if (!layer.style.labels) return;
    const markers: Marker[] = [];
    const home = layer.id === 'my-properties';
    for (const f of (data.features || []).slice(0, 200)) {
      // a ward's name sits on its top edge, clear of the pins inside it; a citizen's home above its plot
      const box = layer.id === 'wards' ? bboxOf(f.geometry) : null;
      const c = box ? ([(box[0] + box[2]) / 2, box[3]] as [number, number]) : centreOf(f.geometry);
      // a ward is named by its number; a citizen's house by its own label
      const text = layer.id === 'wards' && f.properties?.wardNumber != null ? `Ward ${f.properties.wardNumber}` : f.properties?.label;
      if (!c || !text) continue;
      const el = document.createElement('div');
      el.className = `gis-map-label gis-map-label-${layer.id}`;
      if (home) {
        const i = document.createElement('i');
        i.className = 'ri-home-4-fill';
        el.appendChild(i);
      }
      el.appendChild(document.createTextNode(text));
      markers.push(new Marker({ element: el, anchor: home || box ? 'bottom' : 'center', offset: home ? [0, -14] : [0, -2] }).setLngLat(c).addTo(this.map));
    }
    this.labelMarkers.set(layer.id, markers);
    this.bubbleLayout = ''; // the circles make room for the new names
  }
}

/** True for a colour too dark to see on a dark map (navy outlines and the like). */
function isDark(hex: string): boolean {
  const m = /^#([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return false;
  const n = parseInt(m[1], 16);
  const lum = (0.2126 * ((n >> 16) & 255) + 0.7152 * ((n >> 8) & 255) + 0.0722 * (n & 255)) / 255;
  return lum < 0.35;
}

/** A map pin: a round head in the state's colour with a white symbol, on a short point. Drawn at twice the size for sharp screens. */
function drawPin(shape: string, colour: string): ImageData {
  const s = PIN * 2;
  const h = s + 12;
  const cv = document.createElement('canvas');
  cv.width = s;
  cv.height = h;
  const g = cv.getContext('2d')!;
  const cx = s / 2;
  const r = s / 2 - 4;
  // soft ground shadow, then the head with its point
  g.fillStyle = 'rgba(15, 23, 42, 0.18)';
  g.beginPath();
  g.ellipse(cx, h - 4, 9, 3.5, 0, 0, Math.PI * 2);
  g.fill();
  g.fillStyle = colour;
  g.strokeStyle = '#ffffff';
  g.lineWidth = 4;
  g.beginPath();
  g.arc(cx, cx, r, Math.PI * 0.78, Math.PI * 2.22);
  g.lineTo(cx, h - 6);
  g.closePath();
  g.fill();
  g.stroke();
  // the symbol
  g.fillStyle = '#ffffff';
  g.strokeStyle = '#ffffff';
  g.lineWidth = 3;
  g.lineJoin = 'round';
  const y = cx;
  g.beginPath();
  if (shape === 'house') {
    g.moveTo(cx - 12, y - 1);
    g.lineTo(cx, y - 12);
    g.lineTo(cx + 12, y - 1);
    g.lineTo(cx + 8, y - 1);
    g.lineTo(cx + 8, y + 11);
    g.lineTo(cx - 8, y + 11);
    g.lineTo(cx - 8, y - 1);
    g.closePath();
    g.fill();
    g.fillStyle = colour;
    g.fillRect(cx - 3, y + 3, 6, 8);
  } else if (shape === 'drop') {
    g.moveTo(cx, y - 13);
    g.bezierCurveTo(cx + 3, y - 6, cx + 10, y, cx + 10, y + 4);
    g.arc(cx, y + 4, 10, 0, Math.PI);
    g.bezierCurveTo(cx - 10, y, cx - 3, y - 6, cx, y - 13);
    g.fill();
  } else if (shape === 'alert') {
    g.moveTo(cx, y - 12);
    g.lineTo(cx + 13, y + 10);
    g.lineTo(cx - 13, y + 10);
    g.closePath();
    g.fill();
    g.fillStyle = colour;
    g.fillRect(cx - 1.75, y - 4, 3.5, 8);
    g.fillRect(cx - 1.75, y + 5.5, 3.5, 3);
  } else if (shape === 'flag') {
    g.fillRect(cx - 9, y - 12, 3, 24);
    g.moveTo(cx - 6, y - 12);
    g.lineTo(cx + 11, y - 6);
    g.lineTo(cx - 6, y + 1);
    g.closePath();
    g.fill();
  } else if (shape === 'shop') {
    // a shop front: an awning over a counter
    g.moveTo(cx - 12, y - 4);
    g.lineTo(cx - 9, y - 11);
    g.lineTo(cx + 9, y - 11);
    g.lineTo(cx + 12, y - 4);
    g.closePath();
    g.fill();
    g.fillRect(cx - 9, y - 2, 18, 12);
    g.fillStyle = colour;
    g.fillRect(cx - 3, y + 2, 6, 8);
  } else if (shape === 'file') {
    // an application form with a folded corner
    g.moveTo(cx - 8, y - 12);
    g.lineTo(cx + 3, y - 12);
    g.lineTo(cx + 9, y - 6);
    g.lineTo(cx + 9, y + 11);
    g.lineTo(cx - 8, y + 11);
    g.closePath();
    g.fill();
    g.fillStyle = colour;
    g.fillRect(cx - 4, y - 1, 9, 2.5);
    g.fillRect(cx - 4, y + 4, 9, 2.5);
  } else if (shape === 'square') {
    g.strokeRect(cx - 9, y - 9, 18, 18);
    g.fillRect(cx - 4, y - 4, 8, 8);
  } else {
    g.arc(cx, y, 7, 0, Math.PI * 2);
    g.fill();
  }
  return g.getImageData(0, 0, s, h);
}

/** A point to hang a label or a pin on: the average of the outer ring's corners, or the point itself. */
export function centreOf(geometry: any): [number, number] | null {
  if (!geometry) return null;
  if (geometry.type === 'Point') return geometry.coordinates;
  const ring = geometry.type === 'Polygon' ? geometry.coordinates[0] : geometry.type === 'MultiPolygon' ? geometry.coordinates[0][0] : null;
  if (!ring?.length) return null;
  const pts = ring.slice(0, -1);
  return [pts.reduce((s: number, p: number[]) => s + p[0], 0) / pts.length, pts.reduce((s: number, p: number[]) => s + p[1], 0) / pts.length];
}

export function bboxOf(geometry: any): GisBBox | null {
  if (!geometry) return null;
  if (geometry.type === 'Point') {
    const [x, y] = geometry.coordinates;
    return [x, y, x, y];
  }
  const rings = geometry.type === 'Polygon' ? geometry.coordinates : geometry.type === 'MultiPolygon' ? geometry.coordinates.flat() : [];
  const pts: number[][] = rings.flat();
  if (!pts.length) return null;
  return [Math.min(...pts.map((p) => p[0])), Math.min(...pts.map((p) => p[1])), Math.max(...pts.map((p) => p[0])), Math.max(...pts.map((p) => p[1]))];
}

/** A real tile of a base map around a point, for the base map picker's preview. */
export function previewTile(b: GisBasemap, lng: number, lat: number, zoom = 13): string {
  const n = 2 ** zoom;
  const x = Math.floor(((lng + 180) / 360) * n);
  const rad = (lat * Math.PI) / 180;
  const y = Math.floor(((1 - Math.log(Math.tan(rad) + 1 / Math.cos(rad)) / Math.PI) / 2) * n);
  return (b.tiles[0] || '').replace('{z}', String(zoom)).replace('{x}', String(x)).replace('{y}', String(y));
}
