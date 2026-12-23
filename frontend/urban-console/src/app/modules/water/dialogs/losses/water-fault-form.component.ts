import { Component, OnInit, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterAccess } from '../../../../core/models/water.model';
import { FaultKind, WaterDrive, WaterFault } from '../../../../core/models/water-network.model';
import { FieldComponent, MiniMapComponent } from '../../../../shared/ui';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';
import { NO_PROOF, WaterProof, WaterProofComponent } from '../water-proof.component';

/** Log a leak, a burst or an illegal connection where it was found (SRS WTR-FR-023). */
@Component({
  selector: 'app-water-fault-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, MiniMapComponent, WaterDialogComponent, WaterProofComponent],
  template: `
    <app-water-dialog [heading]="drive() ? 'Log a find in ' + drive()!.area.name : 'Log a leak or illegal connection'" saveText="Log it" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <fieldset class="pj-choices"><legend>What it is</legend>
        <label class="pj-choice"><input type="radio" name="kind" value="LEAK" [(ngModel)]="f.kind" /><span>Leak<span class="ptx-cell-note">Goes to a crew at once, with a time limit</span></span></label>
        <label class="pj-choice"><input type="radio" name="kind" value="BURST" [(ngModel)]="f.kind" /><span>Burst main<span class="ptx-cell-note">Goes to a crew as an emergency</span></span></label>
        <label class="pj-choice"><input type="radio" name="kind" value="ILLEGAL" [(ngModel)]="f.kind" /><span>Illegal connection<span class="ptx-cell-note">Opens a case, to be made legal or cut off</span></span></label>
      </fieldset>
      <app-water-proof fieldId="flt" [(value)]="proof" [photoNeeded]="f.kind === 'ILLEGAL'" [photoMissing]="err('flt-photo')" [placeMissing]="err('flt-place')" />
      <p class="ptx-muted">Not at the place now? Click it on the map instead.</p>
      <pj-mini-map [picking]="true" [lat]="proof().latitude" [lng]="proof().longitude" label="Where it is" pickHint="Click where it is" (picked)="proof.set({ photoRef: proof().photoRef, latitude: $event.lat, longitude: $event.lng })" />
      <pj-field label="What you saw" [error]="err('flt-text')"><textarea id="flt-text" class="pj-input" rows="2" maxlength="1000" name="description" [(ngModel)]="f.description"></textarea></pj-field>
      <div class="wtr-form-grid">
        <pj-field label="Address or landmark" [optional]="true"><input class="pj-input" name="address" maxlength="500" [(ngModel)]="f.address" autocomplete="off" /></pj-field>
        <pj-field label="Ward" hint="Worked out from the place when left empty" [optional]="true"><select class="pj-input" name="ward" [(ngModel)]="f.wardId"><option value="">From the map</option>@for (w of access().wards; track w.wardId) { <option [value]="w.wardId">{{ w.wardNumber }} {{ w.wardName }}</option> }</select></pj-field>
      </div>
    </app-water-dialog>
  `,
})
export class WaterFaultFormComponent extends WaterForm<WaterFault> implements OnInit {
  readonly access = input.required<WaterAccess>();
  readonly drive = input<WaterDrive | null>(null);
  readonly startKind = input<FaultKind | ''>('');
  readonly proof = signal<WaterProof>({ ...NO_PROOF });
  f: any = { kind: 'LEAK', description: '', address: '', wardId: '' };

  ngOnInit(): void {
    if (this.startKind()) this.f.kind = this.startKind();
  }

  save(): void {
    const f = this.f;
    const p = this.proof();
    if (!this.fine([[f.kind === 'ILLEGAL' && !p.photoRef, 'flt-photo', 'Take a photo of the illegal connection'], [p.latitude == null, 'flt-place', 'Add the location, or click it on the map'], [f.description.trim().length < 5, 'flt-text', 'Say what you saw (5 letters or more)']])) return;
    this.send(this.water.post('/losses/faults', { kind: f.kind, latitude: p.latitude, longitude: p.longitude, photoRef: p.photoRef || null, description: f.description.trim(), address: f.address.trim() || null, wardId: f.wardId || null, driveNo: this.drive()?.driveNo || null }), 'flt-text');
  }
}
