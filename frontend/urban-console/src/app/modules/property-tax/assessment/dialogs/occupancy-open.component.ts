import { Component, OnInit, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { PtxAccess } from '../../../../core/models/ptx.model';
import { OccupancyCertificate } from '../../../../core/models/ptx-more.model';
import { FieldComponent } from '../../../../shared/ui';
import { PtxDialogComponent, PtxForm } from '../../shared/ptx-dialog.component';
import { PtxFindComponent } from '../../shared/ptx-find.component';

/** Opens the first assessment of a building from its occupancy certificate, adding only what the certificate does not say. */
@Component({
  selector: 'app-occupancy-open',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent, PtxFindComponent],
  template: `
    <app-ptx-dialog heading="Open the assessment" saveText="Open it" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <p class="ptx-panel-note">{{ row().projectName || row().ocNo }}, {{ row().address }}.@if (row().message) { {{ row().message }} }</p>
      <div class="ptx-form-grid">
        <pj-field label="Ward"><select id="oo-ward" class="pj-input" name="ward" [(ngModel)]="f.wardId"><option value="">As the certificate says</option>@for (w of access().wards; track w.wardId) { <option [value]="w.wardId">{{ w.wardNumber }} · {{ w.wardName }}</option> }</select></pj-field>
        <pj-field label="Used for"><select class="pj-input" name="use" [(ngModel)]="f.usageCode"><option value="">As the certificate says</option>@for (c of access().codes.USAGE; track c.code) { <option [value]="c.code">{{ c.nameEn }}</option> }</select></pj-field>
        <pj-field label="Construction"><select class="pj-input" name="con" [(ngModel)]="f.constructionCode"><option value="">The usual one</option>@for (c of access().codes.CONSTRUCTION; track c.code) { <option [value]="c.code">{{ c.nameEn }}</option> }</select></pj-field>
      </div>
      <pj-field label="Vacant plot it stands on" hint="Only if the plot was already taxed as vacant land" [optional]="true"><app-ptx-find fieldId="oo-plot" only="VACANT_LAND" [(value)]="f.upin" /></pj-field>
      <p class="ptx-muted">An application is opened. The inspector measures every floor before the tax is fixed.</p>
    </app-ptx-dialog>
  `,
})
export class OccupancyOpenComponent extends PtxForm<OccupancyCertificate> implements OnInit {
  readonly access = input.required<PtxAccess>();
  readonly row = input.required<OccupancyCertificate>();
  f = { wardId: '', usageCode: '', constructionCode: '', upin: '' };

  ngOnInit(): void {
    this.f.wardId = this.row().wardId || '';
  }

  save(): void {
    const f = this.f;
    this.send(this.ptx.post<OccupancyCertificate>(`/occupancy-certificates/${this.row().id}/open`, { wardId: f.wardId || null, usageCode: f.usageCode || null, constructionCode: f.constructionCode || null, upin: f.upin || null }), 'oo-ward');
  }
}
