import { Component, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Parcel } from '../../../../core/models/ptx-more.model';
import { FieldComponent } from '../../../../shared/ui';
import { PtxDialogComponent, PtxForm } from '../../shared/ptx-dialog.component';

/** Replaces a temporary parcel number with the national land parcel number (ULPIN). */
@Component({
  selector: 'app-ulpin-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent],
  template: `
    <app-ptx-dialog heading="Enter the national parcel number" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <p class="ptx-panel-note">Parcel {{ parcel().parcelNo }}. Every unit on it takes the new number; the old one is kept and can still be searched.</p>
      <pj-field label="ULPIN" hint="14 letters and digits" [error]="err('ul-no')"><input id="ul-no" class="pj-input" name="no" maxlength="14" autocapitalize="characters" [(ngModel)]="ulpin" autocomplete="off" /></pj-field>
      <pj-field label="Where it comes from" hint="For example, the Survey Department’s letter number" [error]="err('ul-from')"><input id="ul-from" class="pj-input" name="from" maxlength="200" [(ngModel)]="source" autocomplete="off" /></pj-field>
    </app-ptx-dialog>
  `,
})
export class UlpinFormComponent extends PtxForm<Parcel> {
  readonly parcel = input.required<Parcel>();
  ulpin = '';
  source = '';

  save(): void {
    const no = this.ulpin.trim().toUpperCase();
    if (!this.fine([[!/^[A-Z0-9]{14}$/.test(no), 'ul-no', 'Enter 14 letters and digits'], [this.source.trim().length < 3, 'ul-from', 'Say where the number comes from']])) return;
    this.send(this.ptx.post<Parcel>(`/parcels/${encodeURIComponent(this.parcel().parcelNo)}/ulpin`, { ulpin: no, source: this.source.trim() }), 'ul-no');
  }
}

/** Gives a property its number on the state's platform; the earlier one is kept. */
@Component({
  selector: 'app-state-number-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent],
  template: `
    <app-ptx-dialog heading="State property number" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <p class="ptx-panel-note">{{ upin() }}.@if (now()) { Its number now is {{ now() }}; it is kept and can still be searched. }</p>
      <pj-field label="Number on the state platform" [error]="err('sn-no')"><input id="sn-no" class="pj-input" name="no" maxlength="40" [(ngModel)]="number" autocomplete="off" /></pj-field>
      <pj-field label="Why it is set" [error]="err('sn-why')"><input id="sn-why" class="pj-input" name="why" [(ngModel)]="reason" autocomplete="off" /></pj-field>
    </app-ptx-dialog>
  `,
})
export class StateNumberFormComponent extends PtxForm<any> {
  readonly upin = input.required<string>();
  readonly now = input('');
  number = '';
  reason = '';

  save(): void {
    if (!this.fine([[this.number.trim().length < 4, 'sn-no', 'Enter the number'], [this.reason.trim().length < 5, 'sn-why', 'Say why']])) return;
    this.send(this.ptx.post(`/properties/${encodeURIComponent(this.upin())}/state-number`, { number: this.number.trim(), reason: this.reason.trim() }), 'sn-no');
  }
}
