import {
  AttributionControl,
  GeoJSONSource,
  LngLatBounds,
  Map as MlMap,
  MapGeoJSONFeature,
  Marker,
  ScaleControl,
  StyleSpecification,
  setWorkerUrl,
} from 'maplibre-gl';
import { GisBasemap, GisBBox, GisLayer } from '../../core/models/gis.model';

/** The one file that talks to MapLibre: the components only ask for layers, base maps, 2D/3D and where to look. */

const SELECT_SRC = 'gis-selection';
let cssLoaded = false;

/** The map's stylesheet and worker are built as separate files (angular.json) and fetched only when a map opens. */
function prepareLibrary(): void {
  if (!cssLoaded) {
    const link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = new URL('maplibre.css', document.baseURI).href;
    document.head.appendChild(link);
    cssLoaded = true;
  }
  setWorkerUrl(new URL('vendor/maplibre/maplibre-gl-worker.mjs', document.baseURI).href);
}

export interface EngineEvents {
  ready: () => void;
  click: (lng: number, lat: number, hits: MapGeoJSONFeature[]) => void;
  move: (lng: number, lat: number) => void;
  view: (zoom: number, pitch: number) => void;
}

export class GisMapEngine {
  private map: MlMap;
  private layerIds = new globalThis.Map<string, string[]>();
  private labelMarkers = new globalThis.Map<string, Marker[]>();
  private visible = new globalThis.Map<string, boolean>();
  private ready = false;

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
      style.layers.push({ id: `bm-${b.id}`, type: 'raster', source: `bm-${b.id}`, layout: { visibility: i === 0 ? 'visible' : 'none' } });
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
    this.map.addControl(new AttributionControl({ compact: true, customAttribution: 'PUROJAS City Map' }), 'bottom-right');
    this.map.addControl(new ScaleControl({ unit: 'metric', maxWidth: 110 }), 'bottom-left');
    // layers can go on as soon as the style is in; 'load' also waits for every base-map tile, which a slow line makes late
    const ready = () => {
      if (this.ready) return;
      this.ready = true;
      this.events.ready();
    };
    this.map.once('style.load', ready);
    this.map.once('load', ready);
    this.map.on('mousemove', (e) => this.events.move(e.lngLat.lng, e.lngLat.lat));
    this.map.on('moveend', () => this.events.view(this.map.getZoom(), this.map.getPitch()));
    this.map.on('click', (e) => {
      const layers = this.interactiveLayers();
      const hits = layers.length ? this.map.queryRenderedFeatures(e.point, { layers }) : [];
      this.events.click(e.lngLat.lng, e.lngLat.lat, hits);
    });
    this.map.on('mousemove', (e) => {
      const layers = this.interactiveLayers();
      const over = layers.length && this.map.queryRenderedFeatures(e.point, { layers }).length;
      this.map.getCanvas().style.cursor = over ? 'pointer' : '';
    });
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
      this.map.addSource(src, { type: 'geojson', data, promoteId: 'id' });
      this.addDrawing(layer, src);
    }
    this.renderLabels(layer, data);
    this.setVisible(layer.id, visible);
  }

  hasLayer(id: string): boolean {
    return this.layerIds.has(id);
  }

  setVisible(id: string, on: boolean): void {
    this.visible.set(id, on);
    for (const lid of this.layerIds.get(id) || []) {
      if (this.map.getLayer(lid)) this.map.setLayoutProperty(lid, 'visibility', on ? 'visible' : 'none');
    }
    for (const m of this.labelMarkers.get(id) || []) m.getElement().style.display = on ? '' : 'none';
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

  resize(): void {
    this.map.resize();
  }

  /**
   * Space taken by panels floating over the map, so zooming to a place centres it in the part that is still visible. It is
   * applied with the next camera move (changing the padding on its own would cut a fly-to short).
   */
  setInsets(left: number, right: number): void {
    this.insets = { left, right };
  }

  private insets = { left: 0, right: 0 };

  private padding(extra = 0) {
    return { top: extra, bottom: extra, left: this.insets.left + extra, right: this.insets.right + extra };
  }

  /** Outlines the chosen place (a feature, or a point) so it stands out whatever layer it came from. */
  select(geometry: any | null): void {
    const src = this.map.getSource(SELECT_SRC) as GeoJSONSource | undefined;
    if (!src) return;
    src.setData({ type: 'FeatureCollection', features: geometry ? [{ type: 'Feature', geometry, properties: {} }] : [] });
    if (!this.map.getLayer('sel-line')) {
      this.map.addLayer({ id: 'sel-fill', type: 'fill', source: SELECT_SRC, filter: ['==', ['geometry-type'], 'Polygon'],
        paint: { 'fill-color': '#facc15', 'fill-opacity': 0.25 } });
      this.map.addLayer({ id: 'sel-line', type: 'line', source: SELECT_SRC, filter: ['==', ['geometry-type'], 'Polygon'],
        paint: { 'line-color': '#facc15', 'line-width': 3.5 } });
      this.map.addLayer({ id: 'sel-point', type: 'circle', source: SELECT_SRC, filter: ['==', ['geometry-type'], 'Point'],
        paint: { 'circle-radius': 13, 'circle-color': 'rgba(250, 204, 21, 0.25)', 'circle-stroke-color': '#facc15', 'circle-stroke-width': 3 } });
    } else {
      ['sel-fill', 'sel-line', 'sel-point'].forEach((id) => this.map.moveLayer(id));
    }
  }

  destroy(): void {
    this.labelMarkers.forEach((list) => list.forEach((m) => m.remove()));
    this.map.remove();
  }

  // ------------------------------------------------------------------------------------------------------------------

  private interactiveLayers(): string[] {
    const out: string[] = [];
    this.layerIds.forEach((ids, layer) => {
      if (this.visible.get(layer) !== false) out.push(...ids.filter((id) => this.map.getLayer(id)));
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

  /** The first point layer already on the map, so new polygons slide in underneath every point layer. */
  private firstPointLayer(): string | undefined {
    for (const [, ids] of this.layerIds) {
      const pt = ids.find((id) => id.endsWith('-circle'));
      if (pt) return pt;
    }
    return undefined;
  }

  private addDrawing(layer: GisLayer, src: string): void {
    const s = layer.style;
    const colour = this.colour(layer);
    const ids: string[] = [];
    const minzoom = layer.minZoom || 0;
    const polygons: any = ['any', ['==', ['geometry-type'], 'Polygon'], ['==', ['geometry-type'], 'MultiPolygon']];
    const points: any = ['==', ['geometry-type'], 'Point'];
    const below = this.firstPointLayer();

    if (s.type === 'fill') {
      this.map.addLayer({ id: `${layer.id}-fill`, type: 'fill', source: src, minzoom, filter: polygons,
        paint: { 'fill-color': colour, 'fill-opacity': s.opacity ?? 0.35 } }, below);
      this.map.addLayer({ id: `${layer.id}-line`, type: 'line', source: src, minzoom, filter: polygons,
        paint: { 'line-color': s.outline || colour, 'line-width': s.width ?? 1 } }, below);
      ids.push(`${layer.id}-fill`, `${layer.id}-line`);
      if (s.radius) {
        // a citizen's property with no outline yet is a point
        this.map.addLayer({ id: `${layer.id}-circle`, type: 'circle', source: src, minzoom, filter: points,
          paint: { 'circle-radius': s.radius, 'circle-color': colour, 'circle-stroke-color': s.outline || '#fff', 'circle-stroke-width': 2 } });
        ids.push(`${layer.id}-circle`);
      }
    } else if (s.type === 'line') {
      this.map.addLayer({ id: `${layer.id}-line`, type: 'line', source: src, minzoom,
        paint: { 'line-color': colour, 'line-width': s.width ?? 1.5, ...(s.dash ? { 'line-dasharray': s.dash } : {}) } }, below);
      ids.push(`${layer.id}-line`);
    } else if (s.type === 'extrusion') {
      this.map.addLayer({ id: `${layer.id}-extrusion`, type: 'fill-extrusion', source: src, minzoom, filter: polygons,
        paint: { 'fill-extrusion-color': colour, 'fill-extrusion-height': ['coalesce', ['get', s.height || 'heightM'], 3],
          'fill-extrusion-opacity': s.opacity ?? 0.8 } }, below);
      ids.push(`${layer.id}-extrusion`);
    } else {
      this.map.addLayer({ id: `${layer.id}-circle`, type: 'circle', source: src, minzoom,
        paint: {
          'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, Math.max(2.5, (s.radius ?? 6) * 0.55), 16, s.radius ?? 6, 19, (s.radius ?? 6) * 1.6],
          'circle-color': colour,
          'circle-stroke-color': s.outline || '#ffffff',
          'circle-stroke-width': s.width ?? (s.ring ? 2 : 1.5),
          'circle-opacity': 0.95,
        } });
      ids.push(`${layer.id}-circle`);
    }
    this.layerIds.set(layer.id, ids);
  }

  /**
   * Names on the map (ward numbers, a citizen's door number) as small HTML tags: a handful per layer, so no font server is
   * needed for map text.
   */
  private renderLabels(layer: GisLayer, data: any): void {
    (this.labelMarkers.get(layer.id) || []).forEach((m) => m.remove());
    if (!layer.style.labels) return;
    const markers: Marker[] = [];
    for (const f of (data.features || []).slice(0, 200)) {
      const c = centreOf(f.geometry);
      // a ward is named by its number; anything else (a citizen's house) by its own label
      const text = layer.id === 'wards' && f.properties?.wardNumber != null ? `Ward ${f.properties.wardNumber}` : f.properties?.label;
      if (!c || !text) continue;
      const el = document.createElement('div');
      el.className = `gis-map-label gis-map-label-${layer.id}`;
      el.textContent = text;
      markers.push(new Marker({ element: el, anchor: 'center' }).setLngLat(c).addTo(this.map));
    }
    this.labelMarkers.set(layer.id, markers);
  }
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
