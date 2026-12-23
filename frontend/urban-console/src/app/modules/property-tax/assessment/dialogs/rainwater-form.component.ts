import { Component, OnInit, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Rainwater } from '../../../../core/models/ptx-more.model';
import { FieldComponent } from '../../../../shared/ui';
import { PtxDialogComponent, PtxForm } from '../../shared/ptx-dialog.component';
import { PtxFindComponent } from '../../shared/ptx-find.component';

/** Records a rainwater harvesting certificate, or that one is required and missing. */
@Component({
  selector: 'app-rainwater-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, PtxDialogComponent, PtxFindComponent],
  template: `
    <app-ptx-dialog heading="Rainwater harvesting" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <pj-field label="Property" [error]="err('rw-upin')"><app-ptx-find fieldId="rw-upin" [(value)]="f.upin" /></pj-field>
      <fieldset class="pj-choices"><legend>What was found</legend>
        <label class="pj-choice"><input type="radio" name="status" value="CERTIFIED" [(ngModel)]="f.status" /><span>A certificate was received<span class="ptx-cell-note">The rebate starts from this half-year and any penalty ends</span></span></label>
        <label class="pj-choice"><input type="radio" name="status" value="MISSING" [(ngModel)]="f.status" /><span>It is required, but there is no certificate<span class="ptx-cell-note">A show-cause notice is prepared before any penalty</span></span></label>
      </fieldset>
      @if (f.status === 'CERTIFIED') {
        <div class="ptx-form-grid">
          <pj-field label="Certificate number" [error]="err('rw-no')"><input id="rw-no" class="pj-input" name="no" maxlength="80" [(ngModel)]="f.certificateNo" autocomplete="off" /></pj-field>
          <pj-field label="Valid until" [optional]="true"><input class="pj-input" type="date" name="to" [(ngModel)]="f.validTo" /></pj-field>
        </div>
      }
      <pj-field [label]="f.status === 'MISSING' ? 'Why it is required here' : 'Note'" [optional]="f.status === 'CERTIFIED'" [error]="err('rw-note')"><textarea id="rw-note" class="pj-input" rows="3" name="note" [(ngModel)]="f.note"></textarea></pj-field>
    </app-ptx-dialog>
  `,
})
export class RainwaterFormComponent extends PtxForm<Rainwater> implements OnInit {
  readonly row = input<Rainwater | null>(null);
  f = { upin: '', status: 'CERTIFIED', certificateNo: '', validTo: '', note: '' };

  ngOnInit(): void {
    this.f.upin = this.row()?.upin || '';
  }

  save(): void {
    const f = this.f;
    const have = f.status === 'CERTIFIED';
    if (!this.fine([[!f.upin, 'rw-upin', 'Choose the property'], [have && !f.certificateNo.trim(), 'rw-no', 'Enter the certificate number'],
      [!have && f.note.trim().length < 5, 'rw-note', 'Say why a structure is required here']])) return;
    this.send(this.ptx.post<Rainwater>('/rainwater', { upin: f.upin, status: f.status, certificateNo: have ? f.certificateNo.trim() : null, validTo: have ? f.validTo || null : null, note: f.note.trim() || null }), 'rw-upin');
  }
}
