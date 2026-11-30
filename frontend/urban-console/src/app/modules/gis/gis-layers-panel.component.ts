import { Component, EventEmitter, Input, Output, computed, inject, signal } from '@angular/core';
import { GisLayer } from '../../core/models/gis.model';
import { IconComponent } from '../../shared/components/icon/icon.component';
import { GisI18nService } from './gis-i18n';

interface Group {
  name: string;
  layers: GisLayer[];
  on: number;
}

/**
 * The layers panel: how many layers there are and how many are on, a search, Show all / Hide all, and the layers grouped by
 * owner (Boundaries, Property Tax, Water & Sewerage, My places), each with a tick, a colour key, its count, "Zoom in to see"
 * below its zoom level and a button to zoom to it.
 */
@Component({
  selector: 'app-gis-layers-panel',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="gis-panel-head">
      <h2>{{ i18n.t('layers') }}</h2>
      <p class="gis-muted">{{ i18n.t('layersCount', { n: layersList().length, m: onCount() }) }}</p>
    </div>
    <div class="gis-panel-tools">
      <label class="gis-input">
        <app-icon name="search" [size]="16"></app-icon>
        <input type="search" [value]="query()" (input)="query.set($any($event.target).value)" [placeholder]="i18n.t('searchLayers')"
          [attr.aria-label]="i18n.t('searchLayers')" />
      </label>
      <div class="gis-panel-actions">
        <button type="button" class="gis-link-btn" (click)="all.emit(true)">{{ i18n.t('showAll') }}</button>
        <button type="button" class="gis-link-btn" (click)="all.emit(false)">{{ i18n.t('hideAll') }}</button>
      </div>
    </div>
    <div class="gis-panel-body">
      @for (g of groups(); track g.name) {
        <section class="gis-group">
          <button type="button" class="gis-group-head" (click)="toggleGroup(g.name)" [attr.aria-expanded]="!closed().has(g.name)">
            <app-icon [name]="closed().has(g.name) ? 'ri-arrow-right-s-line' : 'ri-arrow-down-s-line'" [size]="18"></app-icon>
            <span class="gis-group-name">{{ g.name }}</span>
            <span class="gis-group-count">{{ g.on }}/{{ g.layers.length }}</span>
          </button>
          @if (!closed().has(g.name)) {
            <ul class="gis-layer-list">
              @for (l of g.layers; track l.id) {
                <li class="gis-layer" [class.off]="!visible[l.id]">
                  <label class="gis-layer-main">
                    <input type="checkbox" [checked]="visible[l.id]" (change)="toggle.emit(l.id)" />
                    <span class="gis-swatch" [class]="'gis-swatch ' + swatchShape(l)" [style.background]="swatchFill(l)" [style.border-color]="swatchLine(l)"></span>
                    <span class="gis-layer-text">
                      <span class="gis-layer-title">{{ l.title }}</span>
                      @if (visible[l.id] && zoom < l.minZoom) {
                        <span class="gis-layer-hint"><app-icon name="ri-zoom-in-line" [size]="13"></app-icon> {{ i18n.t('zoomIn') }}</span>
                      } @else {
                        <span class="gis-layer-desc">{{ l.description }}</span>
                      }
                    </span>
                  </label>
                  <span class="gis-layer-count">{{ l.count }}</span>
                  <button type="button" class="gis-icon-btn sm" (click)="zoomTo.emit(l.id)" [disabled]="!l.count" [attr.aria-label]="i18n.t('zoomTo') + ': ' + l.title"
                    [title]="i18n.t('zoomTo')">
                    <app-icon name="ri-focus-3-line" [size]="16"></app-icon>
                  </button>
                </li>
              }
            </ul>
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
  @Output() toggle = new EventEmitter<string>();
  @Output() all = new EventEmitter<boolean>();
  @Output() zoomTo = new EventEmitter<string>();

  query = signal('');
  closed = signal<Set<string>>(new Set());

  get visible(): { [id: string]: boolean } {
    return this.visibleState();
  }

  onCount = computed(() => this.layersList().filter((l) => this.visibleState()[l.id]).length);

  groups = computed<Group[]>(() => {
    const q = this.query().trim().toLowerCase();
    const map = new Map<string, GisLayer[]>();
    for (const l of this.layersList()) {
      if (q && ![l.title, l.group, l.description].some((v) => (v || '').toLowerCase().includes(q))) continue;
      map.set(l.group, [...(map.get(l.group) || []), l]);
    }
    return [...map.entries()].map(([name, layers]) => ({ name, layers, on: layers.filter((l) => this.visibleState()[l.id]).length }));
  });

  toggleGroup(name: string): void {
    const next = new Set(this.closed());
    if (next.has(name)) next.delete(name);
    else next.add(name);
    this.closed.set(next);
  }

  swatchShape(l: GisLayer): string {
    return l.style.type === 'circle' ? 'dot' : l.style.type === 'line' ? 'line' : 'box';
  }

  swatchFill(l: GisLayer): string {
    if (l.style.type === 'line') return 'transparent';
    const first = l.legend[0]?.color || l.style.color || '#64748b';
    return l.legend.length > 1 ? `linear-gradient(135deg, ${l.legend.map((x) => x.color).join(', ')})` : first;
  }

  swatchLine(l: GisLayer): string {
    return l.style.type === 'line' ? l.style.color || '#0b2a5b' : l.style.outline || 'transparent';
  }
}
