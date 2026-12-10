import { Component, EventEmitter, Input, Output, inject, signal } from '@angular/core';
import { GisShapeKind } from '../../core/models/gis.model';
import { GisService } from '../../core/services/gis.service';
import { IconComponent } from '../../shared/components/icon/icon.component';

/**
 * Map data, for platform administrators: for each kind of shape (wards, zones, localities, land parcels, building footprints),
 * how many records have a surveyed shape, an approximate outline drawn from their points, or none yet. From here the city's
 * GIS files are loaded (in a dialog), and the current shapes can be downloaded as a file to correct in a GIS tool and load back.
 */
@Component({
  selector: 'app-gis-data-panel',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="gis-panel-head">
      <h2>Map data</h2>
      <p class="gis-muted">Load the city's surveyed shapes, which replace the approximate outlines, and its roads, land use and places.</p>
    </div>
    <div class="gis-panel-body">
      @for (k of kinds(); track k.kind) {
        <article class="gis-place">
          <div class="gis-data-head">
            <b>{{ k.title }}</b>
            <span class="gis-muted">{{ k.records }} {{ k.open ? 'loaded' : 'on record' }}</span>
          </div>
          <div class="gis-data-bar" role="img" [attr.aria-label]="k.surveyed + ' surveyed, ' + k.approximate + ' approximate, ' + k.missing + ' with no shape'">
            <span class="surveyed" [style.flex-grow]="k.surveyed"></span>
            <span class="approx" [style.flex-grow]="k.approximate"></span>
            <span class="missing" [style.flex-grow]="k.missing"></span>
          </div>
          <ul class="gis-data-keys">
            <li><span class="gis-key" style="--key: #15803d"></span>{{ k.surveyed }} surveyed</li>
            <li><span class="gis-key" style="--key: #ca8a04"></span>{{ k.approximate }} approximate</li>
            <li><span class="gis-key" style="--key: #cbd5e1"></span>{{ k.missing }} no shape</li>
          </ul>
          @if (k.lastLoadedAt) {
            <p class="gis-note-inline"><app-icon name="ri-history-line" [size]="14"></app-icon> Last loaded {{ when(k.lastLoadedAt) }} by {{ k.lastLoadedBy }}</p>
          }
          <div class="gis-data-actions">
            <button type="button" class="gis-mini-btn" (click)="download(k)" [disabled]="!(k.surveyed + k.approximate)">
              <app-icon name="ri-download-2-line" [size]="16"></app-icon> Current shapes</button>
            <button type="button" class="gis-mini-btn solid" (click)="importKind.emit(k)" [disabled]="!k.records && !k.open">
              <app-icon name="ri-upload-2-line" [size]="16"></app-icon> Load shapes</button>
          </div>
        </article>
      } @empty {
        @if (error()) {
          <p class="gis-empty">{{ error() }}</p>
        } @else {
          <div class="gis-place"><div class="gis-skeleton"></div><div class="gis-skeleton short"></div></div>
        }
      }
    </div>
  `,
})
export class GisDataPanelComponent {
  private gis = inject(GisService);
  @Input() set refreshKey(_: number) {
    this.load();
  }
  /** Load shapes for a kind: the workspace opens the dialog above the map. */
  @Output() importKind = new EventEmitter<GisShapeKind>();

  kinds = signal<GisShapeKind[]>([]);
  error = signal('');

  load(): void {
    this.gis.shapesStatus().subscribe({
      next: (r) => {
        this.kinds.set(r.kinds);
        this.error.set('');
      },
      error: () => this.error.set('Map data could not be loaded. Try again in a moment.'),
    });
  }

  /** The shapes on the map now, as a GeoJSON file whose features already carry the name to load them back by. */
  download(k: GisShapeKind): void {
    this.gis.features(k.layerId).subscribe((fc) => {
      const blob = new Blob([JSON.stringify({ type: 'FeatureCollection', features: fc.features }, null, 1)], { type: 'application/geo+json' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `${k.kind.toLowerCase()}-shapes.geojson`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    });
  }

  when(iso: string): string {
    return new Date(iso + (iso.endsWith('Z') ? '' : 'Z')).toLocaleString('en-IN', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  }
}
