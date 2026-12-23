import { Component, OnInit, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterOperator } from '../../../../core/models/water-network.model';
import { FieldComponent } from '../../../../shared/ui';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

/** A licensed operator of desludging and other vehicles. After the licence ends, no trip goes to its vehicles (SRS WTR-FR-027). */
@Component({
  selector: 'app-water-operator-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterDialogComponent],
  template: `
    <app-water-dialog [heading]="operator() ? 'Change ' + operator()!.name : 'Add an operator'" [saveText]="operator() ? 'Save' : 'Add it'" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <pj-field label="Name" [error]="err('opr-name')"><input id="opr-name" class="pj-input" name="name" maxlength="150" [(ngModel)]="f.name" autocomplete="off" /></pj-field>
      <div class="wtr-form-grid">
        <pj-field label="Licence number" [error]="err('opr-no')"><input id="opr-no" class="pj-input" name="no" maxlength="60" [(ngModel)]="f.licenceNo" autocomplete="off" /></pj-field>
        <pj-field label="Licence valid until" [error]="err('opr-until')"><input id="opr-until" class="pj-input" type="date" name="until" [(ngModel)]="f.licenceUntil" /></pj-field>
        <pj-field label="Mobile number" [optional]="true" [error]="err('opr-mobile')"><input id="opr-mobile" class="pj-input" type="tel" name="mobile" maxlength="13" [(ngModel)]="f.mobile" /></pj-field>
      </div>
      <label class="pj-choice"><input type="checkbox" name="active" [(ngModel)]="f.isActive" /><span>Working for the city</span></label>
    </app-water-dialog>
  `,
})
export class WaterOperatorFormComponent extends WaterForm<{ message: string }> implements OnInit {
  readonly operator = input<WaterOperator | null>(null);
  f: any = { name: '', licenceNo: '', licenceUntil: '', mobile: '', isActive: true };

  ngOnInit(): void {
    const o = this.operator();
    if (o) this.f = { name: o.name, licenceNo: o.licenceNo, licenceUntil: o.licenceUntil, mobile: o.mobile || '', isActive: o.isActive };
  }

  save(): void {
    const f = this.f;
    if (!this.fine([[f.name.trim().length < 2, 'opr-name', 'Enter the name'], [f.licenceNo.trim().length < 2, 'opr-no', 'Enter the licence number'], [!f.licenceUntil, 'opr-until', 'Enter the day the licence ends'],
      [!!f.mobile.trim() && !/^(\+91)?[6-9]\d{9}$/.test(f.mobile.trim()), 'opr-mobile', 'Enter a 10-digit mobile number']])) return;
    const body = { name: f.name.trim(), licenceNo: f.licenceNo.trim(), licenceUntil: f.licenceUntil, mobile: f.mobile.trim() || null, isActive: f.isActive };
    const o = this.operator();
    this.send(o ? this.water.put(`/trips/operators/${o.id}`, body) : this.water.post('/trips/operators', body), 'opr-no');
  }
}
