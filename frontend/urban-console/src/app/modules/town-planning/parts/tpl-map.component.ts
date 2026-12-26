import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, OnDestroy, computed, effect, inject, input, model, output, signal, viewChild } from '@angular/core';
import type { GeoJSONSource, Map as MlMap, MapGeoJSONFeature, MapMouseEvent } from 'maplibre-gl';
import { TplShape, TplShapes } from '../../../core/models/tpl.model';
import { GisService } from '../../../core/services/gis.service';
import { TplService } from '../../../core/services/tpl.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { loadBasemaps, loadMapConfig, loadMapLibrary } from '../../../shared/ui/mini-map.component';
import { ShapeGeometry, ShapeKind, ShapePoint, shapeOfPoints } from '../../../shared/ui/shape-map.component';
import { PIECES, pieceKey, pieceToken } from '../tpl-utils';
import { hoverText, metresWide } from './tpl-map-text';

export type TplLayer = 'landUse' | 'roads' | 'areas';
const LAYERS: { key: TplLayer; en: string; te: string; icon: string }[] = [
  { key: 'landUse', en: 'Land use', te: 'భూ వినియోగం', icon: 'ri-landscape-line' }, { key: 'roads', en: 'Roads', te: 'రోడ్లు', icon: 'ri-road-map-line' }, { key: 'areas', en: 'Protected', te: 'రక్షిత ప్రాంతాలు', icon: 'ri-shield-check-line' },
];
export const LAND_KEY: { kind: string; token: string; en: string; te: string }[] = [
  { kind: 'RESIDENTIAL', token: '--pj-land-residential', en: 'Homes', te: 'నివాసం' }, { kind: 'COMMERCIAL', token: '--pj-land-commercial', en: 'Shops and offices', te: 'వాణిజ్యం' }, { kind: 'MIXED', token: '--pj-land-mixed', en: 'Mixed', te: 'మిశ్రమం' },
  { kind: 'INDUSTRIAL', token: '--pj-land-industrial', en: 'Industry', te: 'పరిశ్రమ' }, { kind: 'PUBLIC', token: '--pj-land-public', en: 'Public', te: 'ప్రజా వినియోగం' }, { kind: 'GREEN', token: '--pj-land-green', en: 'Green', te: 'హరితం' },
];
const GROUP_TOKEN: Record<string, string> = { WATER: '--pj-plan-water', NATURE: '--pj-plan-nature', HERITAGE: '--pj-plan-heritage', SAFETY: '--pj-plan-safety', ADS: '--pj-plan-ads' };
/** Closer than this the plan is read as the map moves; further out there would be too much of it. */
const READ_FROM_ZOOM = 12.5;

/** A round mark with a number in it, drawn at twice its size so it stays sharp. */
function circleOf(text: string, ink: string): ImageData {
  const size = 60, pen = Object.assign(document.createElement('canvas'), { width: size, height: size }).getContext('2d')!;
  pen.beginPath();
  pen.arc(size / 2, size / 2, size / 2 - 3, 0, Math.PI * 2);
  pen.fillStyle = token(ink);
  pen.fill();
  pen.lineWidth = 4;
  pen.strokeStyle = token('--pj-surface');
  pen.stroke();
  pen.fillStyle = token('--pj-on-dark');
  pen.font = `600 ${text.length > 2 ? 22 : 27}px ${getComputedStyle(document.body).fontFamily}`;
  pen.textAlign = 'center';
  pen.textBaseline = 'middle';
  pen.fillText(text, size / 2, size / 2 + 1);
  return pen.getImageData(0, 0, size, size);
}

const none = () => ({ type: 'FeatureCollection' as const, features: [] as any[] });
const flat = (c: any): number[][] => (typeof c?.[0] === 'number' ? [c] : (c || []).flatMap(flat));
const token = (t: string) => getComputedStyle(document.documentElement).getPropertyValue(t).trim() || 'gray';

/**
 * The planning map: the land use, roads at their true width with the land their widening will take, and protected areas with the limit
 * around each. It shows one plot among them, lets a person choose a place (`pick`), or draw (`draw`). With `browse` it reads the plan in
 * force as it is moved; otherwise it shows the `shapes` it is given.
 */
@Component({
  selector: 'app-tpl-map',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [IconComponent],
  template: `
    <div class="tm" [class.pick]="pick() || !!draw()" [style.height]="height()">
      <div #canvas class="tm-canvas" role="application" [attr.aria-label]="label()"></div>
      @if (failed()) { <p class="tm-note">{{ L('The map could not load. You can still search by number.', 'మ్యాప్ తెరవలేదు. నంబరుతో వెతకవచ్చు.') }}</p> } @else {
        <div class="tm-layers" role="group" [attr.aria-label]="L('Show on the map', 'మ్యాప్‌పై చూపండి')">
          @for (l of offered(); track l.key) { <button type="button" [attr.aria-pressed]="on()[l.key]" (click)="toggle(l.key)"><app-icon [name]="l.icon" [size]="16"></app-icon><span>{{ te() ? l.te : l.en }}</span></button> }
        </div>
        <div class="tm-tools">
          <button type="button" (click)="zoom(1)" aria-label="Zoom in"><app-icon name="ri-add-line" [size]="20"></app-icon></button>
          <button type="button" (click)="zoom(-1)" aria-label="Zoom out"><app-icon name="ri-subtract-line" [size]="20"></app-icon></button>
          <button type="button" (click)="fit()" [attr.aria-label]="L('Go back to the place', 'స్థలానికి తిరిగి వెళ్లండి')" [title]="L('Go back to the place', 'స్థలానికి తిరిగి వెళ్లండి')"><app-icon name="ri-focus-3-line" [size]="20"></app-icon></button>
        </div>
        @if (tip(); as t) { <div class="tm-tip" [style.left.px]="t.x" [style.top.px]="t.y" aria-hidden="true">@for (line of t.lines; track $index) { <span>{{ line }}</span> }</div> }
        <div class="tm-foot">
          @if (draw()) {
            <div class="tm-draw"><span role="status">{{ words() }}</span>
              @if (points().length && draw() !== 'point') { <button type="button" class="pj-btn pj-btn-secondary" (click)="points.set(points().slice(0, -1))">{{ L('Undo', 'చివరిది తీసివేయండి') }}</button> <button type="button" class="pj-btn pj-btn-tertiary" (click)="points.set([])">{{ L('Start again', 'మళ్లీ మొదలు') }}</button> }
            </div>
          } @else if (far()) { <p class="tm-far" role="status">{{ L('Zoom in to see the plan', 'ప్రణాళిక చూడటానికి దగ్గరగా జూమ్ చేయండి') }}</p> }
          @if (key().length) { <ul class="tm-key" [attr.aria-label]="L('Colours on the map', 'మ్యాప్ రంగులు')">@for (k of key(); track k.en) { <li><i [class]="k.look" [style.--c]="'var(' + k.token + ')'"></i>{{ te() ? k.te : k.en }}</li> }</ul> }
        </div>
      }
    </div>
  `,
  styles: `
    :host { display: block; min-width: 0; }
    .tm { position: relative; isolation: isolate; border: 1px solid var(--pj-line); border-radius: var(--pj-radius-md); overflow: hidden; background: var(--pj-canvas); }
    .tm-canvas { position: absolute; inset: 0; width: 100%; height: 100%; }
    .tm.pick ::ng-deep .maplibregl-canvas { cursor: crosshair; }
    .tm-note { position: absolute; inset: 0; display: grid; place-items: center; margin: 0; padding: var(--pj-space-4); color: var(--pj-slate); text-align: center; }
    .tm-layers { position: absolute; top: var(--pj-space-3); left: var(--pj-space-3); right: calc(var(--pj-touch-min) + 2 * var(--pj-space-3)); z-index: 2; display: flex; flex-wrap: wrap; gap: var(--pj-space-2); pointer-events: none; }
    .tm-layers button { pointer-events: auto; display: inline-flex; align-items: center; gap: var(--pj-space-1); min-height: var(--pj-touch-min); padding: 0 var(--pj-space-3); border: 1px solid var(--pj-line); border-radius: var(--pj-radius-full); background: var(--pj-surface); color: var(--pj-slate); font: inherit; font-size: var(--pj-text-small); cursor: pointer; box-shadow: 0 1px 3px var(--pj-scrim); transition: background-color var(--pj-motion-fast) var(--pj-ease), color var(--pj-motion-fast) var(--pj-ease); }
    .tm-layers button[aria-pressed='true'] { background: var(--pj-navy); border-color: var(--pj-navy); color: var(--pj-on-dark); }
    .tm-layers button:focus-visible, .tm-tools button:focus-visible { outline: var(--pj-focus-ring); outline-offset: 2px; }
    .tm-tools { position: absolute; top: var(--pj-space-3); right: var(--pj-space-3); z-index: 2; display: flex; flex-direction: column; border: 1px solid var(--pj-line); border-radius: var(--pj-radius-sm); overflow: hidden; background: var(--pj-surface); }
    .tm-tools button { display: grid; place-items: center; width: var(--pj-touch-min); height: var(--pj-touch-min); border: 0; background: transparent; color: var(--pj-navy); cursor: pointer; }
    .tm-tools button + button { border-top: 1px solid var(--pj-line); }
    .tm-tools button:hover { background: var(--pj-selected); }
    .tm-tools button:focus-visible { outline-offset: -3px; }
    .tm-tip { position: absolute; z-index: 4; display: grid; max-width: 16rem; padding: var(--pj-space-1) var(--pj-space-2); border-radius: var(--pj-radius-sm); background: var(--pj-navy); color: var(--pj-on-dark); font-size: var(--pj-text-small); line-height: 1.4; pointer-events: none; transform: translate(12px, 12px); }
    .tm-tip span + span { opacity: 0.85; }
    .tm-foot { position: absolute; left: var(--pj-space-3); right: var(--pj-space-3); bottom: var(--pj-space-6); z-index: 2; display: flex; flex-direction: column; align-items: flex-start; gap: var(--pj-space-2); pointer-events: none; }
    .tm-foot > * { pointer-events: auto; }
    .tm-draw { display: flex; flex-wrap: wrap; align-items: center; gap: var(--pj-space-2); padding: var(--pj-space-2) var(--pj-space-3); border: 1px solid var(--pj-line); border-radius: var(--pj-radius-sm); background: var(--pj-surface); }
    .tm-far { margin: 0; padding: var(--pj-space-1) var(--pj-space-3); border-radius: var(--pj-radius-full); background: var(--pj-navy); color: var(--pj-on-dark); font-size: var(--pj-text-small); }
    .tm-key { display: none; flex-wrap: wrap; gap: var(--pj-space-1) var(--pj-space-3); margin: 0; padding: var(--pj-space-1) var(--pj-space-3); border-radius: var(--pj-radius-sm); background: var(--pj-surface); border: 1px solid var(--pj-line); list-style: none; font-size: var(--pj-text-caption); color: var(--pj-navy); }
    .tm-key li { display: inline-flex; align-items: center; gap: var(--pj-space-1); }
    .tm-key i { width: 12px; height: 12px; border-radius: 3px; background: color-mix(in srgb, var(--c) 55%, var(--pj-surface)); border: 1px solid var(--c); }
    .tm-key i.ring { background: transparent; border: 2px dashed var(--c); }
    .tm-key i.line { height: 5px; border: 0; background: var(--c); }
    @media (min-width: 768px) { .tm-key { display: flex; } }
  `,
})
export class TplMapComponent implements AfterViewInit, OnDestroy {
  /** The land the page is about. */
  readonly plot = input<ShapeGeometry | null | undefined>(null);
  readonly shapes = input<TplShapes | null | undefined>(null);
  /** Things of the page's own drawn over the plan: what a draft changes, the plots of a layout. */
  readonly marked = input<TplShape[]>([]);
  readonly browse = input(false);
  /** What the page's own colours mean. */
  readonly legend = input<{ token: string; look: string; en: string; te: string }[]>([]);
  /** The one of `marked` that is pointed out. */
  readonly lit = input('');
  /** The plan as it stood on another day. */
  readonly day = input('');
  readonly pick = input(false);
  readonly draw = input<ShapeKind | ''>('');
  readonly points = model<ShapePoint[]>([]);
  readonly label = input('Planning map');
  readonly height = input('min(66vh, 560px)');
  readonly te = input(false);
  /** Where to open when there is nothing to show yet. */
  readonly centre = input<[number, number] | null>(null);
  readonly start = input<Partial<Record<TplLayer, boolean>>>({});
  readonly picked = output<{ latitude: number; longitude: number }>();
  /** A land use or a road of the plan was clicked, on a map that is not waiting for a place. */
  readonly piece = output<TplShape>();
  /** A shape of `marked` was clicked. */
  readonly chosen = output<string>();

  readonly failed = signal(false);
  readonly on = signal<Record<TplLayer, boolean>>({ landUse: true, roads: true, areas: true });
  readonly tip = signal<{ x: number; y: number; lines: string[] } | null>(null);
  readonly far = signal(false);
  private readonly seen = signal<TplShapes | null>(null);
  private readonly ready = signal(false);
  private readonly canvas = viewChild.required<ElementRef<HTMLDivElement>>('canvas');
  private readonly gis = inject(GisService);
  private readonly api = inject(TplService);
  private map?: MlMap;
  private gone = false;
  private turn = 0;
  private fittedTo = '';

  readonly drawn = computed<TplShapes>(() => this.seen() || this.shapes() || { landUse: [], roads: [], areas: [] });
  readonly offered = computed(() => LAYERS.filter((l) => this.browse() || this.drawn()[l.key].length));
  readonly key = computed(() => {
    const d = this.drawn(), on = this.on(), out: { token: string; look: string; en: string; te: string }[] = [...this.legend()];
    const pieces = this.marked().filter((m) => m.layer === 'PLOT'), has = new Set(pieces.map(pieceKey));
    if (pieces.length) return PIECES.filter((p) => has.has(p.key)).map((p) => ({ ...p, look: '' }));
    if (on.landUse) out.push(...LAND_KEY.filter((k) => d.landUse.some((f) => f.kind === k.kind)).map((k) => ({ ...k, look: '' })));
    if (on.roads && d.roads.some((r) => (r.plannedWidthM || 0) > (r.widthM || 0))) out.push({ token: '--pj-problem-ink', look: 'line', en: 'Land a road will take', te: 'రోడ్డుకు పోయే భూమి' });
    if (on.areas && d.areas.some((a) => a.limit)) out.push({ token: '--pj-plan-water', look: 'ring', en: 'Limit around a protected area', te: 'రక్షిత ప్రాంతం పరిమితి' });
    return out;
  });

  constructor() {
    effect(() => {
      const d = this.drawn(), on = this.on();
      if (!this.ready()) return;
      const put = (id: string, rows: TplShape[], show: boolean, of: (f: TplShape) => any = (f) => f.geometry) =>
        (this.map!.getSource(id) as GeoJSONSource).setData({ type: 'FeatureCollection', features: show ? rows.filter((f) => of(f)).map((f) => ({ type: 'Feature', geometry: of(f), properties: this.facts(f) })) : [] } as any);
      put('landUse', d.landUse, on.landUse);
      put('roads', d.roads, on.roads);
      put('areas', d.areas, on.areas);
      put('limits', d.areas, on.areas, (f) => f.limit);
    });
    effect(() => {
      const plot = this.plot(), marked = this.marked(), draw = this.draw(), points = this.points();
      if (!this.ready()) return;
      const shape = draw ? shapeOfPoints(points, draw) || (points.length > 1 ? { type: 'LineString', coordinates: points } : null) : null;
      const set = (id: string, features: any[]) => (this.map!.getSource(id) as GeoJSONSource).setData({ type: 'FeatureCollection', features } as any);
      set('plot', [plot, shape].filter((g): g is ShapeGeometry => !!g).map((geometry) => ({ type: 'Feature', geometry, properties: {} })));
      set('dots', draw ? points.map((p) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: p }, properties: {} })) : []);
      const own = marked.filter((f) => f.geometry).map((f) => ({ type: 'Feature', geometry: f.geometry, properties: { ...this.facts(f), id: f.id || f.key || '', label: f.label || '', lit: !!this.lit() && (f.id || f.key) === this.lit(), tint: f.tint ? token(f.tint) : f.problem ? token('--pj-problem-ink') : f.layer === 'PLOT' ? token(pieceToken(f)) : f.layer === 'LANDUSE' && f.kind ? this.facts(f)['colour'] : token('--pj-navy') } }));
      set('marked', own.filter((f) => f.geometry!.type !== 'Point'));
      set('spots', own.filter((f) => f.geometry!.type === 'Point'));
      // moves only when the page is about something new, not when a layer is switched or a corner is drawn
      const about = JSON.stringify([plot?.coordinates, plot ? 0 : marked.map((m) => m.id || m.key)]);
      if ((plot || marked.length) && about !== this.fittedTo) { const first = !this.fittedTo; this.fittedTo = about; this.fit(first ? 0 : undefined); }
    });
    effect(() => { this.day(); if (this.ready() && this.browse()) this.read(); });
  }

  L(en: string, te: string): string {
    return this.te() ? te : en;
  }

  private facts(f: TplShape): Record<string, any> {
    const name = this.te() ? undefined : f.name;
    return { ...f, name: name ?? f.name, geometry: undefined, limit: undefined, token: undefined, colour: token(f.areaNo ? GROUP_TOKEN[f.group || ''] || '--pj-plan-safety' : LAND_KEY.find((k) => k.kind === f.kind)?.token || '--pj-plan-road'),
      wide: metresWide(f.widthM), planned: (f.plannedWidthM || 0) > (f.widthM || 0) ? f.plannedWidthM : 0, tip: JSON.stringify(hoverText(f, this.te())) };
  }

  words(): string {
    const n = this.points().length;
    if (this.draw() === 'point') return n ? this.L('Marked. Click again to move it.', 'గుర్తించారు. మార్చడానికి మళ్లీ నొక్కండి.') : this.L('Click the place on the map.', 'మ్యాప్‌పై స్థలాన్ని నొక్కండి.');
    if (this.draw() === 'line') return n < 2 ? this.L('Click along it, from start to end.', 'మొదటి నుండి చివరి వరకు నొక్కండి.') : this.L(`${n} points. Go on, or stop here.`, `${n} బిందువులు. కొనసాగించండి లేదా ఇక్కడ ఆపండి.`);
    return n < 3 ? this.L('Click each corner, going round it.', 'చుట్టూ ప్రతి మూలను నొక్కండి.') : this.L(`${n} corners. Add more, or stop here.`, `${n} మూలలు. మరిన్ని జోడించండి లేదా ఇక్కడ ఆపండి.`);
  }

  async ngAfterViewInit(): Promise<void> {
    this.on.update((v) => ({ ...v, ...this.start() }));
    try {
      const ml = await loadMapLibrary(), base = (await loadBasemaps(this.gis))[0], extent = (await loadMapConfig(this.gis)).extent as any, centre = this.centre();
      if (this.gone) return;
      if (!base) throw new Error('no base map');
      const map = (this.map = new ml.Map({
        container: this.canvas().nativeElement,
        style: { version: 8, sources: { base: { type: 'raster', tiles: base.tiles, tileSize: 256, attribution: base.attribution, maxzoom: base.maxZoom } },
          layers: [{ id: 'base', type: 'raster', source: 'base', ...(base.muted ? { paint: { 'raster-saturation': -0.88, 'raster-brightness-min': 0.22, 'raster-contrast': -0.18 } } : {}) }] },
        ...(centre ? { center: centre, zoom: 14 } : extent ? { bounds: extent, fitBoundsOptions: { padding: 24 } } : { center: [0, 0] as [number, number], zoom: 1 }), attributionControl: { compact: true }, dragRotate: false, pitchWithRotate: false, maxZoom: 20,
      }));
      map.once('load', () => { if (!this.gone) { this.layers(map); this.ready.set(true); } });
      map.on('moveend', () => { if (this.browse()) this.read(); });
      map.on('click', (e) => this.click(e));
      map.on('mousemove', (e) => this.hover(e));
      map.on('mouseout', () => this.tip.set(null));
    } catch {
      this.failed.set(true);
    }
  }

  private layers(map: MlMap): void {
    for (const id of ['landUse', 'roads', 'limits', 'areas', 'marked', 'plot', 'dots']) map.addSource(id, { type: 'geojson', data: none() });
    // places that would lie over each other are one circle with their number, red when one of them is late
    map.addSource('spots', { type: 'geojson', data: none(), cluster: true, clusterRadius: 26, clusterMaxZoom: 18, clusterProperties: { bad: ['max', ['case', ['==', ['get', 'problem'], true], 1, 0]] } } as any);
    map.on('styleimagemissing', (e) => { const said = /^spots-(\S+)-([01])$/.exec(e.id); if (said && !map.hasImage(e.id)) map.addImage(e.id, circleOf(said[1], said[2] === '1' ? '--pj-problem-ink' : '--pj-navy'), { pixelRatio: 2 }); });
    // a road is drawn as wide as it is on the ground: pixels for a metre double with every step of zoom
    const at = map.getCenter().lat, metre = (512 * 2 ** 10) / (40075016.7 * Math.cos((at * Math.PI) / 180));
    const onGround = (of: any, least: number) => ['interpolate', ['exponential', 2], ['zoom'], 10, ['max', least, ['*', of, metre]], 20, ['max', least, ['*', of, metre * 1024]]] as any;
    const colour = ['get', 'colour'] as any, round = { 'line-cap': 'round', 'line-join': 'round' } as const, navy = token('--pj-navy'), red = token('--pj-problem-ink');
    map.addLayer({ id: 'use-fill', type: 'fill', source: 'landUse', paint: { 'fill-color': colour, 'fill-opacity': 0.34 } });
    map.addLayer({ id: 'use-line', type: 'line', source: 'landUse', paint: { 'line-color': colour, 'line-width': 1, 'line-opacity': ['interpolate', ['linear'], ['zoom'], 14.5, 0, 16, 0.8] } });
    map.addLayer({ id: 'road-planned', type: 'line', source: 'roads', filter: ['>', ['get', 'planned'], 0], layout: { 'line-join': 'round' }, paint: { 'line-color': red, 'line-opacity': 0.45, 'line-width': onGround(['get', 'planned'], 3) } });
    map.addLayer({ id: 'road-now', type: 'line', source: 'roads', layout: { 'line-join': 'round' }, paint: { 'line-color': token('--pj-surface'), 'line-width': onGround(['get', 'wide'], 1.5) } });
    map.addLayer({ id: 'road-mid', type: 'line', source: 'roads', layout: round, paint: { 'line-color': token('--pj-plan-road'), 'line-width': 1.25, 'line-opacity': ['interpolate', ['linear'], ['zoom'], 14, 0.35, 16, 0.9] } });
    map.addLayer({ id: 'limit-fill', type: 'fill', source: 'limits', paint: { 'fill-color': colour, 'fill-opacity': 0.08 } });
    map.addLayer({ id: 'limit-line', type: 'line', source: 'limits', paint: { 'line-color': colour, 'line-width': 2, 'line-dasharray': [2, 1.5] } });
    map.addLayer({ id: 'area-fill', type: 'fill', source: 'areas', filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': colour, 'fill-opacity': 0.42 } });
    map.addLayer({ id: 'area-line', type: 'line', source: 'areas', filter: ['!=', ['geometry-type'], 'Point'], layout: round, paint: { 'line-color': colour, 'line-width': 2.5 } });
    map.addLayer({ id: 'area-dot', type: 'circle', source: 'areas', filter: ['==', ['geometry-type'], 'Point'], paint: { 'circle-radius': 7, 'circle-color': colour, 'circle-stroke-color': token('--pj-surface'), 'circle-stroke-width': 2 } });
    const mark = ['get', 'tint'] as any;
    map.addLayer({ id: 'marked-fill', type: 'fill', source: 'marked', filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': mark, 'fill-opacity': ['case', ['==', ['get', 'layer'], 'PLOT'], 0.62, 0.3] as any } });
    map.addLayer({ id: 'marked-line', type: 'line', source: 'marked', filter: ['!=', ['geometry-type'], 'Point'], layout: round, paint: { 'line-color': ['case', ['==', ['get', 'layer'], 'PLOT'], navy, mark] as any, 'line-width': ['case', ['get', 'lit'], 5, ['==', ['get', 'layer'], 'PLOT'], 1.25, 2.5] as any } });
    map.addLayer({ id: 'marked-dot', type: 'circle', source: 'spots', filter: ['!', ['has', 'point_count']], paint: { 'circle-radius': 7, 'circle-color': mark, 'circle-stroke-color': token('--pj-surface'), 'circle-stroke-width': 2 } });
    map.addLayer({ id: 'marked-many', type: 'symbol', source: 'spots', filter: ['has', 'point_count'], layout: { 'icon-image': ['concat', 'spots-', ['to-string', ['get', 'point_count_abbreviated']], '-', ['to-string', ['get', 'bad']]], 'icon-allow-overlap': true } });
    map.addLayer({ id: 'plot-halo', type: 'line', source: 'plot', filter: ['!=', ['geometry-type'], 'Point'], layout: round, paint: { 'line-color': token('--pj-surface'), 'line-width': 7 } });
    map.addLayer({ id: 'plot-fill', type: 'fill', source: 'plot', filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': token('--pj-saffron'), 'fill-opacity': 0.25 } });
    map.addLayer({ id: 'plot-line', type: 'line', source: 'plot', filter: ['!=', ['geometry-type'], 'Point'], layout: round, paint: { 'line-color': navy, 'line-width': 3.5 } });
    map.addLayer({ id: 'plot-dot', type: 'circle', source: 'plot', filter: ['==', ['geometry-type'], 'Point'], paint: { 'circle-radius': 10, 'circle-color': token('--pj-saffron'), 'circle-stroke-color': navy, 'circle-stroke-width': 3 } });
    map.addLayer({ id: 'dots', type: 'circle', source: 'dots', paint: { 'circle-radius': 6, 'circle-color': token('--pj-surface'), 'circle-stroke-color': navy, 'circle-stroke-width': 3 } });
  }

  /** The plan and the protected areas inside the view, once it stops moving; an answer to an older view is dropped. */
  private read(): void {
    const map = this.map!, turn = ++this.turn, b = map.getBounds();
    this.far.set(map.getZoom() < READ_FROM_ZOOM);
    if (this.far()) return this.seen.set({ landUse: [], roads: [], areas: [] });
    const box = [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map((x) => x.toFixed(6)).join(','), on = this.day();
    const plan = this.api.get<{ features: TplShape[] }>('/plan-map', { bbox: box, on }), areas = this.api.get<{ features: TplShape[] }>('/area-map', { bbox: box, on });
    plan.subscribe({ next: (p) => {
      if (turn !== this.turn || this.gone) return;
      this.seen.update((s) => ({ areas: s?.areas || [], landUse: p.features.filter((f) => f.layer === 'LANDUSE'), roads: p.features.filter((f) => f.layer === 'ROAD') }));
    }, error: () => undefined });
    areas.subscribe({ next: (a) => { if (turn === this.turn && !this.gone) this.seen.update((s) => ({ landUse: s?.landUse || [], roads: s?.roads || [], areas: a.features })); }, error: () => undefined });
  }

  private under(e: MapMouseEvent): MapGeoJSONFeature[] {
    return this.ready() ? this.map!.queryRenderedFeatures([[e.point.x - 3, e.point.y - 3], [e.point.x + 3, e.point.y + 3]], { layers: ['marked-many', 'marked-dot', 'marked-line', 'marked-fill', 'area-dot', 'area-line', 'area-fill', 'limit-fill', 'road-planned', 'road-now', 'use-fill'] }) : [];
  }

  private hover(e: MapMouseEvent): void {
    const under = this.under(e), many = under.find((f) => f.properties['cluster']);
    const lines = many ? [this.L(`${many.properties['point_count']} here. Click to see each.`, `ఇక్కడ ${many.properties['point_count']}. విడిగా చూడటానికి నొక్కండి.`)] : [...new Set(under.map((f) => (JSON.parse(f.properties['tip'] || '""') as string)).filter(Boolean))].slice(0, 3);
    this.tip.set(lines.length ? { x: Math.min(e.point.x, this.canvas().nativeElement.clientWidth - 200), y: Math.min(e.point.y, this.canvas().nativeElement.clientHeight - 90), lines } : null);
  }

  private click(e: MapMouseEvent): void {
    const p: ShapePoint = [e.lngLat.lng, e.lngLat.lat];
    if (this.draw() === 'point') return this.points.set([p]);
    if (this.draw()) return this.points.update((all) => [...all, p]);
    const many = this.under(e).find((f) => f.properties['cluster']);
    if (many) return void this.spread(many);
    const mine = this.under(e).find((f) => ['marked', 'spots'].includes(f.source) && f.properties['id']);
    if (mine) return this.chosen.emit(mine.properties['id']);
    if (this.pick()) return this.picked.emit({ latitude: p[1], longitude: p[0] });
    const id = this.under(e).find((f) => ['roads', 'landUse'].includes(f.source) && f.properties['id'])?.properties['id'];
    const mineToo = id && [...this.drawn().roads, ...this.drawn().landUse].find((x) => x.id === id);
    if (mineToo) this.piece.emit(mineToo);
  }

  /** A circle with a number opens into the places it stands for. */
  private async spread(many: MapGeoJSONFeature): Promise<void> {
    const zoom = await (this.map!.getSource('spots') as GeoJSONSource).getClusterExpansionZoom(many.properties['cluster_id']);
    if (!this.gone) this.map!.easeTo({ center: (many.geometry as any).coordinates, zoom: zoom + 0.4, duration: this.calm() ? 0 : 400 });
  }

  toggle(l: TplLayer): void {
    this.on.update((v) => ({ ...v, [l]: !v[l] }));
  }

  private calm(): boolean {
    return typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
  }

  zoom(by: number): void {
    this.map?.easeTo({ zoom: this.map.getZoom() + by, duration: this.calm() ? 0 : 200 });
  }

  fit(duration = this.calm() ? 0 : 600): void {
    const plot = this.plot(), all = [...flat(plot?.coordinates), ...(plot ? [] : this.marked().flatMap((m) => flat(m.geometry?.coordinates))), ...this.points()];
    if (!all.length || !this.map) return;
    const xs = all.map((p) => p[0]), ys = all.map((p) => p[1]);
    this.map.fitBounds([[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]], { padding: 90, maxZoom: 17.4, duration });
  }

  ngOnDestroy(): void {
    this.gone = true;
    this.map?.remove();
  }
}
