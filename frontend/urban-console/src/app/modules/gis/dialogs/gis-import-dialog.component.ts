import { Component, EventEmitter, HostListener, Input, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GisImportResult, GisShapeKind } from '../../../core/models/gis.model';
import { GisService } from '../../../core/services/gis.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';

const MAX_FEATURES = 20000;

/** A KML file's placemarks as GeoJSON: points, lines and polygons, with their names and data fields as properties. */
function fromKml(text: string): any {
  const doc = new DOMParser().parseFromString(text, 'application/xml');
  if (doc.getElementsByTagName('parsererror').length) throw new Error('not KML');
  const first = (el: Element, tag: string) => el.getElementsByTagName(tag)[0] as Element | undefined;
  const coords = (el: Element | undefined): number[][] =>
    (first(el ?? doc.documentElement, 'coordinates')?.textContent ?? '').trim().split(/\s+/).filter(Boolean)
      .map((c) => c.split(',').slice(0, 2).map(Number)).filter((c) => c.length === 2 && c.every(Number.isFinite));
  const features = Array.from(doc.getElementsByTagName('Placemark')).map((p) => {
    const properties: Record<string, string> = {};
    const name = first(p, 'name')?.textContent?.trim();
    if (name) properties['name'] = name;
    for (const d of Array.from(p.getElementsByTagName('Data'))) {
      properties[d.getAttribute('name') ?? ''] = first(d, 'value')?.textContent?.trim() ?? '';
    }
    for (const d of Array.from(p.getElementsByTagName('SimpleData'))) properties[d.getAttribute('name') ?? ''] = d.textContent?.trim() ?? '';
    const polygon = first(p, 'Polygon');
    const line = first(p, 'LineString');
    const point = first(p, 'Point');
    const geometry = polygon ? { type: 'Polygon', coordinates: [coords(first(polygon, 'outerBoundaryIs'))] }
      : line ? { type: 'LineString', coordinates: coords(line) }
        : point ? { type: 'Point', coordinates: coords(point)[0] } : null;
    return { type: 'Feature', properties, geometry };
  });
  return { type: 'FeatureCollection', features };
}

/**
 * Loading surveyed shapes for one kind of record: pick a GeoJSON file, see what is in it, say why, load it, then see what was
 * matched, what was replaced and what could not be matched or was not a polygon. Nothing is guessed: an unmatched shape is
 * listed back, not attached to the nearest record.
 */
@Component({
  selector: 'app-gis-import-dialog',
  standalone: true,
  imports: [FormsModule, IconComponent],
  template: `
    <div class="gis-modal-backdrop" (click)="close()"></div>
    <section class="gis-modal" role="dialog" aria-modal="true" aria-labelledby="gis-import-title">
      <header class="gis-card-head">
        <div>
          <p class="gis-eyebrow">Load shapes</p>
          <h2 id="gis-import-title">{{ kind.title }}</h2>
        </div>
        <button type="button" class="gis-icon-btn" (click)="close()" aria-label="Close" title="Close"><app-icon name="close" [size]="20"></app-icon></button>
      </header>

      <div class="gis-card-body">
        @if (!result()) {
          <p class="gis-muted gis-modal-p">
            @switch (kind.kind) {
              @case ('ROAD') { Road lines as GeoJSON or KML. Give each a <b>name</b> and its width as <b>width_ft</b>, <b>width_m</b> or <b>row_m</b>; add
                <b>notified</b> for a street notified for trade. An OpenStreetMap extract works too: its widths are estimated and marked approximate. }
              @case ('LANDUSE') { Land use areas of the master plan as GeoJSON or KML polygons, each with <b>landuse</b>: residential, commercial, mixed,
                industrial, public or green. }
              @case ('PLACE') { Schools, hospitals, markets, parks and places of worship as GeoJSON or KML points, each with a <b>name</b> and <b>kind</b>: school, hospital or worship. }
              @default { A GeoJSON file of polygons in WGS84 (longitude, latitude), as exported from QGIS or ArcGIS. Each shape must name its
                record in a property called <b>{{ kind.matchBy }}</b>. Tip: download the current shapes, correct them, and load them back. }
            }
          </p>

          <label class="gis-drop" [class.has]="!!fileName()">
            <input type="file" accept=".geojson,.json,.kml,application/geo+json,application/json,application/vnd.google-earth.kml+xml" (change)="pick($event)" />
            <app-icon [name]="fileName() ? 'ri-file-check-line' : 'ri-upload-cloud-2-line'" [size]="26"></app-icon>
            <span>{{ fileName() || 'Choose a .geojson or .kml file' }}</span>
            @if (summary()) { <small>{{ summary() }}</small> }
          </label>
          @if (fileError()) { <p class="gis-error-text" role="alert">{{ fileError() }}</p> }

          <label class="gis-field">
            <span>Why are these shapes being loaded? <small>(kept in the audit trail)</small></span>
            <textarea rows="2" [(ngModel)]="reason" placeholder="e.g. Ward boundaries from the GIS cell, survey of October 2026"></textarea>
          </label>

          <div class="gis-modal-actions">
            <button type="button" class="gis-btn" (click)="close()">Cancel</button>
            <button type="button" class="gis-btn solid" (click)="load()" [disabled]="!data || reason.trim().length < 5 || busy()">
              {{ busy() ? 'Loading…' : 'Load ' + count() + ' shapes' }}</button>
          </div>
        } @else {
          @if (result(); as r) {
            <div class="gis-result-grid">
              <div><b>{{ r.created + r.replaced }}</b><span>loaded</span></div>
              <div><b>{{ r.replaced }}</b><span>replaced an outline</span></div>
              <div [class.warn]="r.unmatchedCount"><b>{{ r.unmatchedCount }}</b><span>not matched</span></div>
              <div [class.warn]="r.invalidCount"><b>{{ r.invalidCount }}</b><span>{{ kind.open ? 'not usable' : 'not a polygon' }}</span></div>
            </div>
            @if (r.unmatchedCount) {
              <h3>Not matched to a record</h3>
              <p class="gis-muted">No record on file has these names. Check the <b>{{ kind.matchBy }}</b> values in the file.</p>
              <p class="gis-chips">@for (u of r.unmatched; track u) { <span class="gis-chip">{{ u }}</span> }
                @if (r.unmatchedCount > r.unmatched.length) { <span class="gis-muted">and {{ r.unmatchedCount - r.unmatched.length }} more</span> }</p>
            }
            @if (r.invalidCount) {
              <h3>{{ kind.open ? 'Not the right shape' : 'Not a polygon' }}</h3>
              <p class="gis-chips">@for (u of r.invalid; track u) { <span class="gis-chip">{{ u }}</span> }</p>
            }
            <div class="gis-modal-actions">
              <button type="button" class="gis-btn solid" (click)="close()">Done</button>
            </div>
          }
        }
      </div>
    </section>
  `,
})
export class GisImportDialogComponent {
  private gis = inject(GisService);
  @Input({ required: true }) kind!: GisShapeKind;
  @Output() closed = new EventEmitter<void>();
  @Output() loaded = new EventEmitter<GisImportResult>();

  data: any = null;
  reason = '';
  fileName = signal('');
  summary = signal('');
  fileError = signal('');
  count = signal(0);
  busy = signal(false);
  result = signal<GisImportResult | null>(null);

  pick(ev: Event): void {
    const file = (ev.target as HTMLInputElement).files?.[0];
    this.data = null;
    this.summary.set('');
    this.fileError.set('');
    this.count.set(0);
    if (!file) return;
    this.fileName.set(file.name);
    file.text().then(
      (text) => {
        let fc: any;
        try {
          fc = file.name.toLowerCase().endsWith('.kml') ? fromKml(text) : JSON.parse(text);
        } catch {
          this.fileError.set('This file is not valid JSON. Export it from your GIS tool as GeoJSON.');
          return;
        }
        if (fc?.type !== 'FeatureCollection' || !Array.isArray(fc.features)) {
          this.fileError.set('This is not a GeoJSON FeatureCollection.');
          return;
        }
        if (fc.features.length > MAX_FEATURES) {
          this.fileError.set(`It has ${fc.features.length} shapes; load at most ${MAX_FEATURES} at a time.`);
          return;
        }
        const types = new Map<string, number>();
        for (const f of fc.features) {
          const t = f?.geometry?.type || 'no geometry';
          types.set(t, (types.get(t) || 0) + 1);
        }
        this.data = fc;
        this.count.set(fc.features.length);
        this.summary.set(`${fc.features.length} shapes · ${[...types].map(([t, n]) => `${n} ${t}`).join(', ')}`);
      },
      () => this.fileError.set('The file could not be read.'),
    );
  }

  load(): void {
    this.busy.set(true);
    this.gis.importShapes(this.kind.kind, this.data, this.reason.trim()).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.result.set(r);
        this.loaded.emit(r);
      },
      error: (e) => {
        this.busy.set(false);
        this.fileError.set(e?.error?.detail ? String(e.error.detail) : 'The shapes could not be loaded. Try again.');
      },
    });
  }

  @HostListener('document:keydown.escape')
  close(): void {
    if (!this.busy()) this.closed.emit();
  }
}
