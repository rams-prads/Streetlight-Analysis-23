import { Component, Input, computed, inject, signal } from '@angular/core';
import { GisLayer } from '../../core/models/gis.model';
import { GisI18nService } from './gis-i18n';
import { MODULE_LOOK } from './gis-layers-panel.component';

/**
 * Legend (spec 7.4): what the colours mean, for the layers that are on the map now, grouped by the service that owns them.
 * The keys come from the server with each layer, so a new layer brings its own.
 */
@Component({
  selector: 'app-gis-legend-panel',
  standalone: true,
  template: `
    <div class="gis-panel-head">
      <h2>{{ i18n.t('legend') }}</h2>
      <p class="gis-muted">{{ i18n.t('legendHint') }}</p>
    </div>
    <div class="gis-panel-body">
      @for (g of groups(); track g.name) {
        <section class="gis-group">
          <h3 class="gis-group-title"><span [class]="'gis-tone-dot ' + g.tone"></span>{{ g.name }}</h3>
          @for (l of g.layers; track l.id) {
            <div class="gis-legend-layer">
              <p class="gis-lcard-title">{{ l.title }}</p>
              <ul class="gis-keys">
                @for (k of l.legend; track k.label) {
                  <li><span [class]="'gis-key ' + k.shape" [style.--key]="k.color"></span>{{ k.label }}</li>
                }
              </ul>
            </div>
          }
        </section>
      } @empty {
        <p class="gis-empty">{{ i18n.t('legendEmpty') }}</p>
      }
    </div>
  `,
})
export class GisLegendPanelComponent {
  readonly i18n = inject(GisI18nService);
  private readonly list = signal<GisLayer[]>([]);
  private readonly on = signal<{ [id: string]: boolean }>({});

  @Input() set layers(v: GisLayer[]) {
    this.list.set(v || []);
  }
  @Input() set visibleMap(v: { [id: string]: boolean }) {
    this.on.set({ ...(v || {}) });
  }

  readonly groups = computed(() => {
    const out = new Map<string, { name: string; tone: string; layers: GisLayer[] }>();
    for (const l of this.list()) {
      if (!this.on()[l.id] || !l.legend?.length) continue;
      const g = out.get(l.group) || { name: l.group, tone: (MODULE_LOOK[l.module] || MODULE_LOOK['PLT']).tone, layers: [] };
      g.layers.push(l);
      out.set(l.group, g);
    }
    return [...out.values()];
  });
}
