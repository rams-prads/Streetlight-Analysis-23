import { Component, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RtiPenalty } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';
import { todayInIndia } from '../rti-utils';

/** What became of a penalty (GRV-FR-023): recovered from the officer, stayed or set aside by a court, or in force again. */
@Component({
  selector: 'app-rti-penalty-status',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="grv-form">
      <fieldset class="pj-choices">
        <legend>What happened</legend>
        <label class="pj-choice"><input type="radio" name="rti-pen" value="RECOVERED" [(ngModel)]="status" /><span>Recovered from the officer</span></label>
        @if (penalty().status === 'IMPOSED') { <label class="pj-choice"><input type="radio" name="rti-pen" value="STAYED" [(ngModel)]="status" /><span>Stayed by a court</span></label> }
        @else { <label class="pj-choice"><input type="radio" name="rti-pen" value="IMPOSED" [(ngModel)]="status" /><span>Stay lifted: to be recovered again</span></label> }
        <label class="pj-choice"><input type="radio" name="rti-pen" value="SET_ASIDE" [(ngModel)]="status" /><span>Set aside</span></label>
      </fieldset>
      <pj-field label="On"><input class="pj-input short" type="date" [min]="penalty().orderDate" [max]="today" [(ngModel)]="on" /></pj-field>
      <pj-field [label]="status === 'RECOVERED' ? 'Challan or receipt number' : 'Court order number'"><input class="pj-input" maxlength="120" [(ngModel)]="reference" autocomplete="off" /></pj-field>
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">Save</button></div>
    </div>`,
})
export class RtiPenaltyStatusComponent {
  readonly penalty = input.required<RtiPenalty>();
  readonly saved = output<RtiPenalty>();
  private grv = inject(GrvService);
  readonly today = todayInIndia();
  readonly busy = signal(false);
  readonly error = signal('');
  status: RtiPenalty['status'] = 'RECOVERED';
  on = todayInIndia();
  reference = '';

  save(): void {
    if (this.reference.trim().length < 2) {
      this.error.set(this.status === 'RECOVERED' ? 'Enter the challan or receipt number.' : 'Enter the court order number.');
      return;
    }
    this.busy.set(true);
    this.error.set('');
    this.grv.post<RtiPenalty>(`/rti/penalties/${this.penalty().id}/status`, { status: this.status, on: this.on, reference: this.reference.trim() }).subscribe({
      next: (n) => { this.busy.set(false); this.saved.emit(n); },
      error: (e) => { this.busy.set(false); this.error.set(`Not saved: ${grvErrorText(e)}`); },
    });
  }
}
