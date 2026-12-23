import { Component, OnInit, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterAccess } from '../../../../core/models/water.model';
import { WaterArea } from '../../../../core/models/water-network.model';
import { FieldComponent } from '../../../../shared/ui';
import { WaterNetMapComponent } from '../../parts/water-net-map.component';
import { WaterAreaOneComponent } from '../water-area-pick.component';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';
import { WaterWardPickComponent } from '../water-ward-pick.component';

/** Add or change a pressure zone or a DMA, with its wards and its outline (SRS WTR-FR-001). */
@Component({
  selector: 'app-water-area-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterAreaOneComponent, WaterDialogComponent, WaterNetMapComponent, WaterWardPickComponent],
  template: `
    <app-water-dialog [heading]="area() ? 'Change ' + area()!.name : 'Add a zone or DMA'" [saveText]="area() ? 'Save' : 'Add it'" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      @if (!area()) {
        <fieldset class="pj-choices"><legend>What it is</legend>
          <label class="pj-choice"><input type="radio" name="kind" value="DMA" [(ngModel)]="f.kind" /><span>DMA (metered area)<span class="ptx-cell-note">A district metered area: its water is measured where it comes in</span></span></label>
          <label class="pj-choice"><input type="radio" name="kind" value="ZONE" [(ngModel)]="f.kind" /><span>Pressure zone<span class="ptx-cell-note">Fed from one reservoir; holds several DMAs</span></span></label>
        </fieldset>
      }
      <div class="wtr-form-grid">
        <pj-field label="Name" [error]="err('area-name')"><input id="area-name" class="pj-input" name="name" maxlength="120" [(ngModel)]="f.name" autocomplete="off" /></pj-field>
        <pj-field label="Code" hint="For example DMA-14" [error]="err('area-code')"><input id="area-code" class="pj-input short" name="code" maxlength="30" [(ngModel)]="f.code" autocomplete="off" /></pj-field>
      </div>
      @if (f.kind === 'DMA') { <pj-field label="Pressure zone" [optional]="true"><app-water-area-one kind="ZONE" label="Pressure zone" empty="Not in a zone" fieldId="area-parent" [(value)]="f.parentId" /></pj-field> }
      <pj-field label="Wards it lies in" hint="A connection with no place on the map goes by its ward" [error]="err('area-wards')"><app-water-ward-pick fieldId="area-wards" [wards]="access().wards" [(value)]="f.wardIds" /></pj-field>
      <pj-field label="Its outline" hint="Decides which connections are in it" [optional]="true" [error]="err('area-map')">
        @if (redraw()) { <app-water-net-map id="area-map" [small]="true" draw="area" label="Draw the outline" [(points)]="corners" /> }
        @else { <div class="wtr-inline-row"><span>{{ area()?.isApproximate ? 'Drawn from its connections, not surveyed.' : 'Already drawn.' }}</span><button type="button" class="pj-btn pj-btn-secondary" (click)="redraw.set(true)">Draw it again</button></div> }
      </pj-field>
      @if (area()) { <label class="pj-choice"><input type="checkbox" name="isActive" [(ngModel)]="f.isActive" /><span>In use</span></label> }
    </app-water-dialog>
  `,
})
export class WaterAreaFormComponent extends WaterForm<WaterArea & { moved: number }> implements OnInit {
  readonly access = input.required<WaterAccess>();
  readonly area = input<WaterArea | null>(null);
  readonly redraw = signal(true);
  readonly corners = signal<[number, number][]>([]);
  f: any = { kind: 'DMA', name: '', code: '', parentId: '', wardIds: [], isActive: true };

  ngOnInit(): void {
    const a = this.area();
    if (!a) return;
    this.f = { kind: a.kind, name: a.name, code: a.code, parentId: a.parent?.id || '', wardIds: [...a.wardIds], isActive: a.isActive };
    this.redraw.set(!a.hasOutline);
  }

  save(): void {
    const f = this.f;
    const p = this.corners();
    if (!this.fine([[f.name.trim().length < 2, 'area-name', 'Give it a name'], [!f.code.trim(), 'area-code', 'Give it a code'], [!f.wardIds.length, 'area-wards', 'Choose at least one ward'],
      [p.length > 0 && p.length < 3, 'area-map', 'Mark at least three corners, or start again and leave it empty']])) return;
    const a = this.area();
    const body = { kind: f.kind, name: f.name.trim(), code: f.code.trim(), parentId: f.kind === 'DMA' ? f.parentId || null : null, wardIds: f.wardIds, isActive: f.isActive,
      boundary: p.length > 2 ? { type: 'Polygon', coordinates: [[...p, p[0]]] } : null };
    this.send(a ? this.water.put(`/network/areas/${a.id}`, body) : this.water.post('/network/areas', body), 'area-name');
  }
}
