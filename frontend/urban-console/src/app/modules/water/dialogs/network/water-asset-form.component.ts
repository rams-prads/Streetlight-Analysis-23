import { Component, OnInit, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterAsset, WaterAssetKind } from '../../../../core/models/water-network.model';
import { FieldComponent } from '../../../../shared/ui';
import { isLine } from '../../network-utils';
import { WaterNetMapComponent } from '../../parts/water-net-map.component';
import { WaterAreaOneComponent } from '../water-area-pick.component';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

/** Add or change one thing on the network: a pipe, valve, bulk meter, sampling point, hydrant, reservoir, filling point or plant (SRS WTR-FR-001, 034). */
@Component({
  selector: 'app-water-asset-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterAreaOneComponent, WaterDialogComponent, WaterNetMapComponent],
  template: `
    <app-water-dialog [heading]="asset() ? 'Change ' + asset()!.name : 'Add to the network'" [saveText]="asset() ? 'Save' : 'Add it'" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <div class="wtr-form-grid">
        @if (!asset()) {
          <pj-field label="What it is" [error]="err('as-kind')"><select id="as-kind" class="pj-input" name="kind" [(ngModel)]="f.kind" (ngModelChange)="points.set([])"><option value="">Choose</option>@for (k of kinds(); track k.kind) { <option [value]="k.kind">{{ k.nameEn }}</option> }</select></pj-field>
        }
        <pj-field label="Name" hint="As the crews call it" [error]="err('as-name')"><input id="as-name" class="pj-input" name="name" maxlength="150" [(ngModel)]="f.name" autocomplete="off" /></pj-field>
        @if (!asset()) { <pj-field label="Number in your register" hint="Numbered here when left empty" [optional]="true"><input class="pj-input" name="no" maxlength="40" [(ngModel)]="f.assetNo" autocomplete="off" /></pj-field> }
        @if (sized()) { <pj-field label="Size (mm)" [optional]="true" [error]="err('as-size')"><input id="as-size" class="pj-input short" type="number" min="10" max="5000" name="size" [(ngModel)]="f.sizeMm" /></pj-field> }
        @if (line(f.kind)) { <pj-field label="Material" hint="For example DI, PVC, CI" [optional]="true"><input class="pj-input short" name="material" maxlength="40" [(ngModel)]="f.material" /></pj-field> }
        <pj-field [label]="line(f.kind) ? 'Year laid' : 'Year fixed'" [optional]="true" [error]="err('as-year')"><input id="as-year" class="pj-input short" type="number" name="year" [(ngModel)]="f.laidYear" /></pj-field>
      </div>
      @if (f.kind === 'BULK_METER') {
        <div class="wtr-form-grid">
          <pj-field label="Measures water going into" [error]="err('as-into')"><app-water-area-one kind="" label="Area it measures into" empty="Choose a zone or DMA" fieldId="as-into" [(value)]="f.intoAreaId" /></pj-field>
          <pj-field label="Coming from" hint="Only when another area passes it on" [optional]="true"><app-water-area-one kind="" label="Area the water comes from" empty="From the source" fieldId="as-from" [(value)]="f.fromAreaId" /></pj-field>
        </div>
      }
      @if (f.kind === 'SAMPLING_POINT') { <pj-field label="A sample every (days)" [error]="err('as-every')"><input id="as-every" class="pj-input short" type="number" min="1" max="365" name="every" [(ngModel)]="f.sampleEveryDays" /></pj-field> }
      @if (f.kind) {
        <pj-field [label]="line(f.kind) ? 'Where it runs' : 'Where it is'" [error]="err('as-map')">
          <app-water-net-map id="as-map" [small]="true" [draw]="line(f.kind) ? 'line' : 'point'" [label]="line(f.kind) ? 'Draw the line' : 'Mark the place'" [(points)]="points" />
        </pj-field>
      }
    </app-water-dialog>
  `,
})
export class WaterAssetFormComponent extends WaterForm<WaterAsset> implements OnInit {
  readonly kinds = input.required<WaterAssetKind[]>();
  readonly asset = input<WaterAsset | null>(null);
  /** The kind the list is showing, chosen already. */
  readonly startKind = input('');
  readonly points = signal<[number, number][]>([]);
  readonly line = isLine;
  f: any = {};

  ngOnInit(): void {
    const a = this.asset();
    this.f = { kind: a?.kind || this.startKind(), assetNo: '', name: a?.name || '', sizeMm: a?.sizeMm ?? null, material: a?.material || '', laidYear: a?.laidYear ?? null, intoAreaId: a?.intoArea?.id || '',
      fromAreaId: a?.fromArea?.id || '', sampleEveryDays: a?.sampleEveryDays ?? 30 };
    if (a) this.points.set(a.line ? [...a.line.coordinates] : [[a.longitude, a.latitude]]);
  }

  sized(): boolean {
    return ['PIPE', 'VALVE', 'BULK_METER', 'HYDRANT', 'SEWER_LINE', 'MANHOLE'].includes(this.f.kind);
  }

  save(): void {
    const f = this.f;
    const p = this.points();
    const pipe = isLine(f.kind);
    const year = Number(f.laidYear) || null;
    if (!this.fine([[!f.kind, 'as-kind', 'Choose what it is'], [f.name.trim().length < 2, 'as-name', 'Give it a name'], [!!f.sizeMm && (f.sizeMm < 10 || f.sizeMm > 5000), 'as-size', 'Enter a size from 10 to 5000 mm'],
      [!!year && (year < 1850 || year > new Date().getFullYear()), 'as-year', 'Enter a year up to this one'], [f.kind === 'BULK_METER' && !f.intoAreaId, 'as-into', 'Choose the area whose water it measures'],
      [f.kind === 'SAMPLING_POINT' && !(f.sampleEveryDays >= 1 && f.sampleEveryDays <= 365), 'as-every', 'Enter from 1 to 365 days'],
      [pipe ? p.length < 2 : !p.length, 'as-map', pipe ? 'Mark the line with at least two points' : 'Mark the place on the map']])) return;
    const a = this.asset();
    const body = { kind: f.kind, assetNo: f.assetNo.trim() || null, name: f.name.trim(), sizeMm: this.sized() ? f.sizeMm || null : null, material: pipe ? f.material.trim() || null : null, laidYear: year,
      intoAreaId: f.kind === 'BULK_METER' ? f.intoAreaId : null, fromAreaId: f.kind === 'BULK_METER' ? f.fromAreaId || null : null, sampleEveryDays: f.kind === 'SAMPLING_POINT' ? Number(f.sampleEveryDays) : null,
      latitude: pipe ? null : p[0][1], longitude: pipe ? null : p[0][0], line: pipe ? { type: 'LineString', coordinates: p } : null };
    this.send(a ? this.water.put(`/network/assets/${encodeURIComponent(a.assetNo)}`, body) : this.water.post('/network/assets', body), 'as-name');
  }
}
