import { Component, EventEmitter, Input, Output, computed, inject, signal } from '@angular/core';
import { GisLayer, GisView } from '../../core/models/gis.model';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { GisI18nService } from './gis-i18n';

interface Group {
  name: string;
  module: string;
  layers: GisLayer[];
}

/** Each module's colour and symbol, so a layer is recognised before its name is read. */
export const MODULE_LOOK: { [code: string]: { icon: string; tone: string } } = {
  PLT: { icon: 'ri-map-2-line', tone: 'plt' },
  PTX: { icon: 'ri-government-line', tone: 'ptx' },
  WTR: { icon: 'ri-drop-line', tone: 'wtr' },
};

/**
 * Layers: Quick views first (one tap sets the layers for a job), then every layer as a card with a switch, grouped by the
 * service that owns it. A layer that is on shows its colour key under it, so there is no separate legend to look for.
 */
@Component({
  selector: 'app-gis-layers-panel',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="gis-panel-head">
      <h2>{{ i18n.t('layers') }}</h2>
      <p class="gis-muted">{{ i18n.t('onMap', { n: layersList().length, m: onCount() }) }}</p>
    </div>
    <div class="gis-panel-body">
      @if (views.length) {
        <section class="gis-views" [attr.aria-label]="i18n.t('quickViews')">
          <h3 class="gis-eyebrow">{{ i18n.t('quickViews') }}</h3>
          <div class="gis-view-chips">
            @for (v of views; track v.id) {
              <button type="button" class="gis-view-chip" [class.on]="activeView() === v.id" [attr.aria-pressed]="activeView() === v.id" (click)="applyView.emit(v)">
                <app-icon [name]="v.icon" [size]="16"></app-icon>{{ v.title }}
              </button>
            }
          </div>
        </section>
      }

      <div class="gis-layer-tools">
        <label class="gis-input">
          <app-icon name="search" [size]="16"></app-icon>
          <input type="search" [value]="query()" (input)="query.set($any($event.target).value)" [placeholder]="i18n.t('searchLayers')"
            [attr.aria-label]="i18n.t('searchLayers')" />
        </label>
        <button type="button" class="gis-link-btn" (click)="all.emit(onCount() < layersList().length)">
          {{ onCount() < layersList().length ? i18n.t('showAll') : i18n.t('hideAll') }}</button>
      </div>

      @for (g of groups(); track g.name) {
        <section class="gis-group">
          <h3 class="gis-group-title"><span class="gis-tone-dot" [class]="'gis-tone-dot ' + look(g.module).tone"></span>{{ g.name }}</h3>
          @for (l of g.layers; track l.id) {
            <article class="gis-lcard" [class.on]="visible[l.id]">
              <div class="gis-lcard-main">
                <span class="gis-lcard-icon" [class]="'gis-lcard-icon ' + look(l.module).tone"><app-icon [name]="iconFor(l)" [size]="18"></app-icon></span>
                <span class="gis-lcard-text">
                  <span class="gis-lcard-title">{{ l.title }}</span>
                  @if (visible[l.id] && zoom < l.minZoom) {
                    <span class="gis-lcard-hint"><app-icon name="ri-zoom-in-line" [size]="13"></app-icon> {{ i18n.t('zoomIn') }}</span>
                  } @else {
                    <span class="gis-lcard-sub">{{ l.count }} · {{ l.description }}</span>
                  }
                </span>
                <button type="button" class="gis-switch" role="switch" [attr.aria-checked]="!!visible[l.id]" [attr.aria-label]="l.title"
                  (click)="toggle.emit(l.id)"><span></span></button>
              </div>
              @if (visible[l.id]) {
                <div class="gis-lcard-foot">
                  <ul class="gis-keys">
                    @for (k of l.legend; track k.label) {
                      <li><span class="gis-key" [class]="'gis-key ' + k.shape" [style.--key]="k.color" [attr.data-dark]="k.shape === 'line' && isDarkColour(k.color) ? '1' : null"></span>{{ k.label }}</li>
                    }
                  </ul>
                  @if (l.count) {
                    <button type="button" class="gis-text-btn" (click)="zoomTo.emit(l.id)"><app-icon name="ri-focus-3-line" [size]="14"></app-icon> {{ i18n.t('zoomTo') }}</button>
                  }
                </div>
              }
            </article>
          }
        </section>
      } @empty {
        <p class="gis-empty">{{ i18n.t('noLayers') }}</p>
      }
    </div>
  `,
})
export class GisLayersPanelComponent {
  i18n = inject(GisI18nService);
  layersList = signal<GisLayer[]>([]);
  private visibleState = signal<{ [id: string]: boolean }>({});

  @Input() set layers(v: GisLayer[]) {
    this.layersList.set(v || []);
  }
  @Input() set visibleMap(v: { [id: string]: boolean }) {
    this.visibleState.set({ ...(v || {}) });
  }
  @Input() zoom = 0;
  @Input() views: GisView[] = [];
  @Output() toggle = new EventEmitter<string>();
  @Output() all = new EventEmitter<boolean>();
  @Output() zoomTo = new EventEmitter<string>();
  @Output() applyView = new EventEmitter<GisView>();

  query = signal('');

  get visible(): { [id: string]: boolean } {
    return this.visibleState();
  }

  onCount = computed(() => this.layersList().filter((l) => this.visibleState()[l.id]).length);

  /** The quick view whose layers are exactly the ones on, if any. */
  activeView(): string | null {
    const on = new Set(this.layersList().filter((l) => this.visibleState()[l.id]).map((l) => l.id));
    const v = this.views.find((x) => x.layers.length === on.size && x.layers.every((id) => on.has(id)));
    return v?.id ?? null;
  }

  groups = computed<Group[]>(() => {
    const q = this.query().trim().toLowerCase();
    const map = new Map<string, Group>();
    for (const l of this.layersList()) {
      if (q && ![l.title, l.group, l.description].some((v) => (v || '').toLowerCase().includes(q))) continue;
      const g = map.get(l.group) || { name: l.group, module: l.module, layers: [] };
      g.layers.push(l);
      map.set(l.group, g);
    }
    return [...map.values()];
  });

  /** A key colour too dark to see in dark mode (the navy ward outline); the dark look lightens it, as the map does. */
  isDarkColour(hex: string): boolean {
    const m = /^#([0-9a-f]{6})$/i.exec((hex || '').trim());
    if (!m) return false;
    const n = parseInt(m[1], 16);
    return (0.2126 * ((n >> 16) & 255) + 0.7152 * ((n >> 8) & 255) + 0.0722 * (n & 255)) / 255 < 0.35;
  }

  look(module: string) {
    return MODULE_LOOK[module] || MODULE_LOOK['PLT'];
  }

  /** The symbol a layer is drawn with, else its owner's. */
  iconFor(l: GisLayer): string {
    const pins: { [k: string]: string } = { house: 'ri-home-4-line', drop: 'ri-drop-line', alert: 'ri-alarm-warning-line', flag: 'ri-flag-line',
      square: 'ri-checkbox-blank-line' };
    if (l.style.icon) return pins[l.style.icon] || this.look(l.module).icon;
    if (l.style.type === 'extrusion') return 'ri-building-2-line';
    if (l.style.type === 'line' || l.group === 'Boundaries') return 'ri-shape-line';
    if (l.id.includes('parcel') || l.id.includes('propert')) return 'ri-layout-grid-line';
    return this.look(l.module).icon;
  }
}
