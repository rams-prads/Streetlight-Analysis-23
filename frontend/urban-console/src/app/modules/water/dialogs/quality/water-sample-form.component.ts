import { Component, OnInit, input } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { SamplingPoint, WaterSample } from '../../../../core/models/water-network.model';
import { FieldComponent } from '../../../../shared/ui';
import { localInput } from '../../call-utils';
import { WaterDialogComponent, WaterForm } from '../water-dialog.component';

/** A sample taken at a sampling point, on its way to the laboratory (SRS WTR-FR-024). */
@Component({
  selector: 'app-water-sample-form',
  standalone: true,
  imports: [FormsModule, FieldComponent, WaterDialogComponent],
  template: `
    <app-water-dialog [heading]="'Sample at ' + point().name" saveText="Save the sample" [errors]="errors()" [busy]="busy()" (save)="save()" (closed)="closed.emit(null)">
      <fieldset class="pj-choices"><legend>Why it is taken</legend>
        <label class="pj-choice"><input type="radio" name="reason" value="ROUTINE" [(ngModel)]="f.reason" /><span>It is due</span></label>
        @if (point().last?.status === 'FAILED') { <label class="pj-choice"><input type="radio" name="reason" value="RETEST" [(ngModel)]="f.reason" /><span>To test again after {{ point().last!.sampleNo }} failed</span></label> }
        <label class="pj-choice"><input type="radio" name="reason" value="COMPLAINT" [(ngModel)]="f.reason" /><span>Someone complained</span></label>
      </fieldset>
      @if (f.reason === 'COMPLAINT') { <pj-field label="Complaint number" [error]="err('smp-complaint')"><input id="smp-complaint" class="pj-input" name="complaint" maxlength="40" [(ngModel)]="f.complaintNo" autocomplete="off" /></pj-field> }
      <pj-field label="Taken at" [error]="err('smp-at')"><input id="smp-at" class="pj-input" type="datetime-local" name="at" [(ngModel)]="f.takenAt" /></pj-field>
      <pj-field label="Note" hint="For example: smell, colour" [optional]="true"><input class="pj-input" name="note" maxlength="1000" [(ngModel)]="f.note" autocomplete="off" /></pj-field>
    </app-water-dialog>
  `,
})
export class WaterSampleFormComponent extends WaterForm<WaterSample> implements OnInit {
  readonly point = input.required<SamplingPoint>();
  f: any = { reason: 'ROUTINE', complaintNo: '', takenAt: localInput(0), note: '' };

  ngOnInit(): void {
    if (this.point().last?.status === 'FAILED') this.f.reason = 'RETEST';
  }

  save(): void {
    const f = this.f;
    const at = new Date(f.takenAt);
    if (!this.fine([[f.reason === 'COMPLAINT' && !f.complaintNo.trim(), 'smp-complaint', 'Give the complaint number'], [!f.takenAt || at > new Date() || at < new Date(Date.now() - 7 * 864e5), 'smp-at', 'Give a time in the last 7 days']])) return;
    this.send(this.water.post('/quality/samples', { pointNo: this.point().pointNo, reason: f.reason, complaintNo: f.reason === 'COMPLAINT' ? f.complaintNo.trim().toUpperCase() : null, retestOf: f.reason === 'RETEST' ? this.point().last!.sampleNo : null, takenAt: at.toISOString(), note: f.note.trim() || null }), 'smp-at');
  }
}
