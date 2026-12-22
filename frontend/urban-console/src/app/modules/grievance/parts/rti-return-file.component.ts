import { Component, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RtiReturnDetail } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';
import { todayInIndia } from '../rti-utils';

/** Records that an RTI return was sent (GRV-FR-024). Its figures are kept as they are now. */
@Component({
  selector: 'app-rti-return-file',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="grv-form">
      <p>The figures are kept as they are today, so the filed return never changes. Check them first.</p>
      <pj-field label="Sent on"><input class="pj-input short" type="date" [max]="today" [(ngModel)]="on" /></pj-field>
      <pj-field label="Letter or acknowledgement number"><input class="pj-input" maxlength="120" [(ngModel)]="reference" autocomplete="off" /></pj-field>
      <pj-field label="Remarks" [optional]="true"><textarea class="pj-input" rows="3" maxlength="2000" [(ngModel)]="remarks"></textarea></pj-field>
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">Mark as filed</button></div>
    </div>`,
})
export class RtiReturnFileComponent {
  readonly ret = input.required<RtiReturnDetail>();
  readonly saved = output<RtiReturnDetail>();
  private grv = inject(GrvService);
  readonly today = todayInIndia();
  readonly busy = signal(false);
  readonly error = signal('');
  on = todayInIndia();
  reference = '';
  remarks = '';

  save(): void {
    if (this.on <= this.ret().to || this.on > this.today) return this.error.set('Choose the day it was sent: after the period ended, and not in the future.');
    if (this.reference.trim().length < 2) return this.error.set('Enter the letter or acknowledgement number.');
    this.busy.set(true);
    this.error.set('');
    this.grv.post<RtiReturnDetail>(`/rti/returns/${this.ret().period}/file`, { on: this.on, reference: this.reference.trim(), remarks: this.remarks.trim() || null }).subscribe({
      next: (r) => { this.busy.set(false); this.saved.emit(r); },
      error: (e) => { this.busy.set(false); this.error.set(`Not filed: ${grvErrorText(e)}`); },
    });
  }
}
