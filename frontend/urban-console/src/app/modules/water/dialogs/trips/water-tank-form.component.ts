import { Component, OnInit, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterAccess } from '../../../../core/models/water.model';
import { SepticTank } from '../../../../core/models/water-network.model';
import { FieldComponent, MiniMapComponent } from '../../../../shared/ui';
import { todayIso } from '../../water-utils';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

/** A septic tank on the emptying cycle: whose it is, how big, and when it was last emptied (SRS WTR-FR-027). */
@Component({
  selector: 'app-water-tank-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, MiniMapComponent, WaterDialogComponent],
  template: `
    <app-water-dialog [heading]="tank() ? 'Change the tank of ' + tank()!.name : 'Add a septic tank'" [saveText]="tank() ? 'Save' : 'Add it'" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <pj-field label="Consumer number" hint="Fills in the name, mobile, address and ward" [optional]="true"><input class="pj-input" name="consumer" maxlength="40" [(ngModel)]="f.consumerNo" autocomplete="off" /></pj-field>
      @if (!f.consumerNo.trim() || tank()) {
        <div class="wtr-form-grid">
          <pj-field label="Owner’s name" [error]="err('tnk-name')"><input id="tnk-name" class="pj-input" name="name" maxlength="150" [(ngModel)]="f.name" /></pj-field>
          <pj-field label="Mobile number" [error]="err('tnk-mobile')"><input id="tnk-mobile" class="pj-input" type="tel" name="mobile" maxlength="13" [(ngModel)]="f.mobile" /></pj-field>
          <pj-field label="Ward" [error]="err('tnk-ward')"><select id="tnk-ward" class="pj-input" name="ward" [(ngModel)]="f.wardId"><option value="">Choose</option>@for (w of access().wards; track w.wardId) { <option [value]="w.wardId">{{ w.wardNumber }} · {{ w.wardName }}</option> }</select></pj-field>
          <pj-field label="Property number (UPIN)" [optional]="true"><input class="pj-input" name="upin" maxlength="50" [(ngModel)]="f.upin" autocomplete="off" /></pj-field>
        </div>
        <pj-field label="Address" [error]="err('tnk-address')"><textarea id="tnk-address" class="pj-input" rows="2" name="address" maxlength="500" [(ngModel)]="f.address"></textarea></pj-field>
      }
      <div class="wtr-form-grid">
        <pj-field label="Holds (kL)" [optional]="true"><input class="pj-input short" type="number" min="0" step="0.1" name="kl" [(ngModel)]="f.sizeKl" /></pj-field>
        <pj-field label="Empty it every (months)" hint="Left empty, the city’s usual cycle" [optional]="true" [error]="err('tnk-every')"><input id="tnk-every" class="pj-input short" type="number" min="1" max="120" name="every" [(ngModel)]="f.everyMonths" /></pj-field>
        <pj-field label="Last emptied" hint="Left empty, it is due now" [optional]="true" [error]="err('tnk-last')"><input id="tnk-last" class="pj-input" type="date" name="last" [max]="today" [(ngModel)]="f.lastEmptiedOn" /></pj-field>
      </div>
      <pj-field label="Where it is" [hint]="f.latitude != null ? 'Marked.' : 'Click the map'" [optional]="true"><pj-mini-map [picking]="true" [lat]="f.latitude" [lng]="f.longitude" label="Map of where the tank is" pickHint="Click where the tank is" (picked)="f.latitude = $event.lat; f.longitude = $event.lng" /></pj-field>
      @if (tank()) { <label class="pj-choice"><input type="checkbox" name="active" [(ngModel)]="f.isActive" /><span>In use</span></label> }
    </app-water-dialog>
  `,
})
export class WaterTankFormComponent extends WaterForm<{ message: string }> implements OnInit {
  readonly access = input.required<WaterAccess>();
  readonly tank = input<SepticTank | null>(null);
  readonly today = todayIso();
  f: any = { consumerNo: '', upin: '', name: '', mobile: '', address: '', wardId: '', latitude: null, longitude: null, sizeKl: null, everyMonths: null, lastEmptiedOn: '', isActive: true, categoryCode: null };

  ngOnInit(): void {
    const t = this.tank();
    if (t) this.f = { ...t, consumerNo: t.consumerNo || '', upin: t.upin || '', lastEmptiedOn: t.lastEmptiedOn || '' };
  }

  save(): void {
    const f = this.f;
    const open = !f.consumerNo.trim();
    if (!this.fine([[open && f.name.trim().length < 2, 'tnk-name', 'Enter the owner’s name'], [open && !/^(\+91)?[6-9]\d{9}$/.test(f.mobile.trim()), 'tnk-mobile', 'Enter a 10-digit mobile number'], [open && !f.wardId, 'tnk-ward', 'Choose the ward'],
      [open && f.address.trim().length < 5, 'tnk-address', 'Enter the address'], [!!f.everyMonths && (f.everyMonths < 1 || f.everyMonths > 120), 'tnk-every', 'Enter from 1 to 120 months'], [f.lastEmptiedOn > this.today, 'tnk-last', 'Choose today or an earlier day']])) return;
    const text = (v: string) => v?.trim() || null;
    const body = { consumerNo: text(f.consumerNo), upin: text(f.upin), name: text(f.name), mobile: text(f.mobile), address: text(f.address), wardId: f.wardId || null, latitude: f.latitude, longitude: f.longitude, categoryCode: f.categoryCode || null,
      sizeKl: Number(f.sizeKl) > 0 ? String(f.sizeKl) : null, everyMonths: f.everyMonths || null, lastEmptiedOn: f.lastEmptiedOn || null, isActive: f.isActive };
    const t = this.tank();
    this.send(t ? this.water.put(`/trips/tanks/${t.id}`, body) : this.water.post('/trips/tanks', body), 'tnk-name');
  }
}
