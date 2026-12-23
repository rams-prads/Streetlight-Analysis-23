import { Component, OnInit, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { PtxAccess } from '../../../../core/models/ptx.model';
import { LicenceOnHome, Segment } from '../../../../core/models/ptx-more.model';
import { FieldComponent } from '../../../../shared/ui';
import { PtxDialogComponent, PtxForm } from '../../shared/ptx-dialog.component';
import { PtxFindComponent } from '../../shared/ptx-find.component';
import { todayIso } from '../../ptx-utils';
import { FLOORS, floorName } from '../floor-words';

/** Records a part of a floor used for something else, or an installation on the roof, with who uses it. */
@Component({
  selector: 'app-segment-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent, PtxFindComponent],
  template: `
    <app-ptx-dialog heading="Record a part use" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <fieldset class="pj-choices"><legend>What it is</legend>
        <label class="pj-choice"><input type="radio" name="kind" value="PART" [(ngModel)]="f.kind" /><span>Part of a floor<span class="ptx-cell-note">A shop, an ATM or an office inside a building taxed for something else</span></span></label>
        <label class="pj-choice"><input type="radio" name="kind" value="ROOFTOP" [(ngModel)]="f.kind" /><span>On the roof<span class="ptx-cell-note">A mobile tower, an antenna or a hoarding</span></span></label>
      </fieldset>
      <pj-field label="Property" [error]="err('sg-upin')"><app-ptx-find fieldId="sg-upin" only="BUILT" [(value)]="f.upin" /></pj-field>
      <div class="ptx-form-grid">
        <pj-field label="Floor"><select class="pj-input" name="floor" [(ngModel)]="f.floorNo">@for (n of floors; track n) { <option [ngValue]="n">{{ floorName(n) }}</option> }</select></pj-field>
        <pj-field label="Area (sq ft)" [error]="err('sg-area')"><input id="sg-area" class="pj-input short" type="number" min="1" step="0.1" inputmode="decimal" name="area" [(ngModel)]="f.areaSqft" /></pj-field>
        @if (f.kind === 'PART') {
          <pj-field label="Used for" [error]="err('sg-use')"><select id="sg-use" class="pj-input" name="use" [(ngModel)]="f.usageCode"><option value="">Choose</option>@for (c of access().codes.USAGE; track c.code) { <option [value]="c.code">{{ c.nameEn }}</option> }</select></pj-field>
        } @else {
          <pj-field label="Installation" [error]="err('sg-use')"><select id="sg-use" class="pj-input" name="rooftop" [(ngModel)]="f.rooftopType"><option value="">Choose</option>@for (c of access().codes.ROOFTOP_TYPE; track c.code) { <option [value]="c.code">{{ c.nameEn }}</option> }</select></pj-field>
        }
      </div>
      <div class="ptx-form-grid">
        <pj-field label="Used by" hint="The person or company" [error]="err('sg-who')"><input id="sg-who" class="pj-input" name="who" maxlength="150" [(ngModel)]="f.occupant" autocomplete="off" /></pj-field>
        <pj-field label="Their mobile number" [optional]="true"><input class="pj-input" type="tel" name="mobile" maxlength="10" [(ngModel)]="f.occupantMobile" autocomplete="off" /></pj-field>
        <pj-field label="They are"><select class="pj-input" name="occ" [(ngModel)]="f.occupancy"><option value="TENANT">A tenant</option><option value="OWNER">The owner</option></select></pj-field>
      </div>
      <div class="ptx-form-grid">
        <pj-field label="From" [error]="err('sg-from')"><input id="sg-from" class="pj-input" type="date" name="from" [(ngModel)]="f.startOn" /></pj-field>
        <pj-field label="Until" hint="Leave empty if there is no last date" [optional]="true" [error]="err('sg-to')"><input id="sg-to" class="pj-input" type="date" name="to" [min]="f.startOn" [(ngModel)]="f.endOn" /></pj-field>
        <pj-field label="Trade licence number" hint="The part ends when the licence ends" [optional]="true"><input class="pj-input" name="licence" maxlength="40" [(ngModel)]="f.licenceNo" autocomplete="off" /></pj-field>
      </div>
      <p class="ptx-muted">Only this part is taxed at the other rate. The rest of the building stays as it is. The tax is worked out again from this half-year.</p>
    </app-ptx-dialog>
  `,
})
export class SegmentFormComponent extends PtxForm<Segment> implements OnInit {
  readonly access = input.required<PtxAccess>();
  readonly upin = input('');
  /** A trade licence on a home: the part it uses, half filled in. */
  readonly licence = input<LicenceOnHome | null>(null);
  readonly floors = FLOORS;
  readonly floorName = floorName;
  f = { kind: 'PART' as 'PART' | 'ROOFTOP', upin: '', floorNo: 0, areaSqft: null as number | null, usageCode: '', rooftopType: '', occupant: '', occupantMobile: '', occupancy: 'TENANT', startOn: todayIso(), endOn: '', licenceNo: '' };

  ngOnInit(): void {
    const l = this.licence();
    this.f.upin = l?.upin || this.upin();
    if (l) Object.assign(this.f, { areaSqft: l.areaSqft, occupant: l.trade, licenceNo: l.licenceNo, usageCode: this.access().codes.USAGE?.find((c) => c.code === 'COMMERCIAL')?.code || '' });
  }

  save(): void {
    const f = this.f;
    const part = f.kind === 'PART';
    if (!this.fine([
      [!f.upin, 'sg-upin', 'Choose the property'], [!(Number(f.areaSqft) > 0), 'sg-area', 'Enter the area'], [part ? !f.usageCode : !f.rooftopType, 'sg-use', part ? 'Choose what it is used for' : 'Choose the installation'],
      [f.occupant.trim().length < 2, 'sg-who', 'Say who uses it'], [!f.startOn, 'sg-from', 'Choose the first date'], [!!f.endOn && f.endOn <= f.startOn, 'sg-to', 'The last date must be after the first'],
    ])) return;
    this.send(this.ptx.post<Segment>('/segments', {
      ...f, areaSqft: Number(f.areaSqft), usageCode: part ? f.usageCode : '', rooftopType: part ? null : f.rooftopType, occupant: f.occupant.trim(),
      occupantMobile: f.occupantMobile.trim() || null, licenceNo: f.licenceNo.trim() || null, endOn: f.endOn || null,
    }), 'sg-area');
  }
}
