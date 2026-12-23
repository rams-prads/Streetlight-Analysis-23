import { Component, OnInit, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TripService, WaterOperator, WaterVehicle } from '../../../../core/models/water-network.model';
import { WaterService } from '../../../../core/services/water.service';
import { FieldComponent } from '../../../../shared/ui';
import { TRIP_SERVICES, everyRow } from '../../network-utils';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

/** A tanker, desludging or jetting vehicle, with who runs it and who drives it (SRS WTR-FR-026, 027). */
@Component({
  selector: 'app-water-vehicle-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterDialogComponent],
  template: `
    <app-water-dialog [heading]="vehicle() ? 'Change ' + vehicle()!.regNo : 'Add a vehicle'" [saveText]="vehicle() ? 'Save' : 'Add it'" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <div class="wtr-form-grid">
        <pj-field label="Registration number" [error]="err('veh-reg')"><input id="veh-reg" class="pj-input" name="reg" maxlength="20" [(ngModel)]="f.regNo" autocomplete="off" /></pj-field>
        <pj-field label="What it does"><select class="pj-input" name="service" [(ngModel)]="f.service">@for (s of services; track s.code) { <option [value]="s.code">{{ s.en }}</option> }</select></pj-field>
        <pj-field label="Holds (kL)" [optional]="f.service === 'JETTING'" [error]="err('veh-kl')"><input id="veh-kl" class="pj-input short" type="number" min="0" step="0.1" name="kl" [(ngModel)]="f.capacityKl" /></pj-field>
        <pj-field label="Driver" hint="Without one it cannot be given a trip" [optional]="true"><select class="pj-input" name="driver" [(ngModel)]="f.driverUsername"><option value="">None</option>@for (d of drivers(); track d.username) { <option [value]="d.username">{{ d.fullName }}</option> }</select></pj-field>
        <pj-field label="Licensed operator" hint="Leave empty for the city’s own vehicle" [optional]="true"><select class="pj-input" name="operator" [(ngModel)]="f.operatorId"><option value="">The city</option>@for (o of operators(); track o.id) { <option [value]="o.id">{{ o.name }}</option> }</select></pj-field>
        <pj-field label="GPS tracker number" hint="So its place comes in by itself" [optional]="true"><input class="pj-input" name="tracker" maxlength="60" [(ngModel)]="f.trackerId" autocomplete="off" /></pj-field>
      </div>
      <label class="pj-choice"><input type="checkbox" name="active" [(ngModel)]="f.isActive" /><span>In service</span></label>
    </app-water-dialog>
  `,
})
export class WaterVehicleFormComponent extends WaterForm<{ message: string }> implements OnInit {
  readonly vehicle = input<WaterVehicle | null>(null);
  readonly services = TRIP_SERVICES;
  readonly drivers = signal<{ username: string; fullName: string }[]>([]);
  readonly operators = signal<WaterOperator[]>([]);
  private api = inject(WaterService);
  f: any = { regNo: '', service: 'TANKER' as TripService, capacityKl: null, operatorId: '', driverUsername: '', trackerId: '', isActive: true };

  ngOnInit(): void {
    const v = this.vehicle();
    if (v) this.f = { regNo: v.regNo, service: v.service, capacityKl: v.capacityKl, operatorId: v.operatorId || '', driverUsername: v.driverUsername || '', trackerId: v.trackerId || '', isActive: v.isActive };
    const lost = () => this.errors.set([{ fieldId: 'veh-reg', text: 'The drivers or operators could not be loaded. Close this and try again' }]);
    this.api.get<{ username: string; fullName: string }[]>('/trips/drivers').subscribe({ next: (d) => this.drivers.set(d), error: lost });
    everyRow<WaterOperator>(this.api, '/trips/operators').subscribe({ next: (o) => this.operators.set(o.filter((x) => x.isActive || x.id === v?.operatorId)), error: lost });
  }

  save(): void {
    const f = this.f;
    if (!this.fine([[f.regNo.replace(/\W/g, '').length < 4, 'veh-reg', 'Enter the registration number'], [f.service !== 'JETTING' && !(Number(f.capacityKl) > 0), 'veh-kl', 'Enter how much it holds']])) return;
    const body = { regNo: f.regNo.trim(), service: f.service, capacityKl: Number(f.capacityKl) > 0 ? String(f.capacityKl) : null, operatorId: f.operatorId || null, driverUsername: f.driverUsername || null, trackerId: f.trackerId.trim() || null, isActive: f.isActive };
    const v = this.vehicle();
    this.send(v ? this.water.put(`/trips/vehicles/${v.id}`, body) : this.water.post('/trips/vehicles', body), 'veh-reg');
  }
}
