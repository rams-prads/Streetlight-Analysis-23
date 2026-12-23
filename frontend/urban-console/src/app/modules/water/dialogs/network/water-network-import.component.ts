import { Component, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterAssetKind } from '../../../../core/models/water-network.model';
import { FieldComponent } from '../../../../shared/ui';
import { plural } from '../../call-utils';
import { errorText } from '../../water-utils';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

interface ImportResult { added: number; updated: number; problems: { line: number; assetNo: string | null; reason: string }[]; problemCount: number }

/** Loads the city's surveyed network from a GeoJSON file, the way GIS software exports it. The same number again updates it. */
@Component({
  selector: 'app-water-network-import',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterDialogComponent],
  template: `
    <app-water-dialog heading="Load a network file" [saveText]="done() ? '' : 'Load it'" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(done())">
      @if (done(); as d) {
        <p class="pj-citizen-note" role="status">{{ plural(d.added, 'item') }} added and {{ d.updated }} updated.@if (d.problemCount) { {{ plural(d.problemCount, 'line was', 'lines were') }} left out.}</p>
        @if (d.problems.length) {
          <h3 class="wtr-block-title">Left out</h3>
          <ul class="wtr-lines">@for (p of d.problems; track $index) { <li><span><b>Item {{ p.line }}</b>@if (p.assetNo) { ({{ p.assetNo }}) }: {{ p.reason }}</span></li> }</ul>
        }
      } @else {
        <pj-field label="File" hint="GeoJSON, up to 20,000 items, in longitude and latitude (WGS 84)" [error]="err('imp-file')"><input id="imp-file" class="pj-input" type="file" accept=".geojson,.json,application/geo+json" (change)="read($event)" /></pj-field>
        <pj-field label="What is in it" hint="Needed when the items do not say their own kind" [optional]="true"><select class="pj-input" name="kind" [(ngModel)]="kind"><option value="">Each item says it (property “kind”)</option>@for (k of kinds(); track k.kind) { <option [value]="k.kind">{{ k.nameEn }}</option> }</select></pj-field>
        @if (features().length) { <p class="ptx-muted" role="status">{{ plural(features().length, 'item') }} in the file.</p> }
        <details class="wtr-details"><summary>What each item may carry</summary><p>assetNo, name, sizeMm, material and laidYear. Items are matched by assetNo, so loading a corrected file again updates them.</p></details>
      }
    </app-water-dialog>
  `,
})
export class WaterNetworkImportComponent extends WaterForm<ImportResult> {
  readonly kinds = input.required<WaterAssetKind[]>();
  readonly plural = plural;
  readonly features = signal<any[]>([]);
  readonly done = signal<ImportResult | null>(null);
  kind = '';

  async read(ev: Event): Promise<void> {
    this.features.set([]);
    const file = (ev.target as HTMLInputElement).files?.[0];
    if (!file) return;
    let list: any[] = [];
    try {
      list = JSON.parse(await file.text()).features;
    } catch {
      /* said below */
    }
    if (this.fine([[!Array.isArray(list) || !list.length, 'imp-file', 'This is not a GeoJSON file with items in it'], [list?.length > 20000, 'imp-file', 'The file has more than 20,000 items. Load it in parts']])) this.features.set(list);
  }

  save(): void {
    if (!this.fine([[!this.features().length, 'imp-file', 'Choose the file to load']])) return;
    this.busy.set(true);
    this.water.post<ImportResult>('/network/import', { kind: this.kind || null, features: this.features() }).subscribe({
      next: (r) => { this.busy.set(false); this.done.set(r); },
      error: (e) => { this.busy.set(false); this.errors.set([{ fieldId: 'imp-file', text: `Nothing was loaded: ${errorText(e)}` }]); },
    });
  }
}
