import { Component, Input, inject } from '@angular/core';
import { GisLayer } from '../../core/models/gis.model';
import { GisI18nService } from './gis-i18n';

/** The colour key for the layers that are on, in the same order as the layers panel. */
@Component({
  selector: 'app-gis-legend',
  standalone: true,
  template: `
    <div class="gis-panel-head">
      <h2>{{ i18n.t('legend') }} ({{ shown().length }})</h2>
    </div>
    <div class="gis-panel-body">
      @for (l of shown(); track l.id) {
        <section class="gis-legend-block">
          <h3>{{ l.title }}</h3>
          <ul>
            @for (item of l.legend; track item.label) {
              <li>
                <span class="gis-key" [class]="'gis-key ' + item.shape" [style.--key]="item.color"></span>
                {{ item.label }}
              </li>
            }
          </ul>
        </section>
      }
      @if (approximate) {
        <p class="gis-note"><span class="gis-key line dashed" style="--key: #64748b"></span>{{ i18n.t('approximate') }}</p>
      }
    </div>
  `,
})
export class GisLegendComponent {
  i18n = inject(GisI18nService);
  @Input() layers: GisLayer[] = [];
  @Input() visible: { [id: string]: boolean } = {};
  @Input() approximate = false;

  shown(): GisLayer[] {
    return this.layers.filter((l) => this.visible[l.id]);
  }
}
