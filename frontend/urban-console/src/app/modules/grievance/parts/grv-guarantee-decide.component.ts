import { Component, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GrvGuaranteeCase } from '../../../core/models/grv.model';
import { GrvService } from '../../../core/services/grv.service';
import { FieldComponent } from '../../../shared/ui';
import { grvErrorText } from '../grv-utils';
import { rupees } from '../rti-utils';

/** Imposing or waiving the penalty on one late complaint (GRV-FR-015). A lower amount, or none, needs a reason. */
@Component({
  selector: 'app-grv-guarantee-decide',
  standalone: true,
  imports: [FormsModule, FieldComponent],
  template: `
    <div class="grv-form">
      <fieldset class="pj-choices">
        <legend>Decision</legend>
        <label class="pj-choice"><input type="radio" name="grv-law" value="IMPOSED" [(ngModel)]="decision" /><span>Impose the penalty</span></label>
        <label class="pj-choice"><input type="radio" name="grv-law" value="WAIVED" [(ngModel)]="decision" /><span>Waive it</span></label>
      </fieldset>
      @if (decision === 'IMPOSED') {
        <pj-field label="Amount in rupees" [hint]="'Under the law: ' + rupees(case().penalty)">
          <input class="pj-input short" type="number" min="0" step="0.01" [max]="case().penalty" [ngModel]="amount ?? case().penalty" (ngModelChange)="amount = $event" />
        </pj-field>
      }
      <pj-field label="Reason" [optional]="!needsReason()"><textarea class="pj-input" rows="3" [(ngModel)]="reason"></textarea></pj-field>
      <pj-field label="Order number" [optional]="true"><input class="pj-input" [(ngModel)]="orderRef" autocomplete="off" /></pj-field>
      @if (error()) { <p class="grv-error" role="alert">{{ error() }}</p> }
      <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="save()" [disabled]="busy()" [attr.aria-busy]="busy()">{{ decision === 'WAIVED' ? 'Waive the penalty' : 'Impose the penalty' }}</button></div>
    </div>
  `,
})
export class GrvGuaranteeDecideComponent {
  readonly case = input.required<GrvGuaranteeCase>();
  readonly saved = output<GrvGuaranteeCase>();
  private grv = inject(GrvService);
  readonly rupees = rupees;
  readonly busy = signal(false);
  readonly error = signal('');
  decision: 'IMPOSED' | 'WAIVED' = 'IMPOSED';
  amount: number | null = null;
  reason = '';
  orderRef = '';

  needsReason(): boolean {
    return this.decision === 'WAIVED' || Number(this.amount ?? this.case().penalty) < this.case().penalty;
  }

  save(): void {
    if (this.needsReason() && this.reason.trim().length < 10) {
      this.error.set(this.decision === 'WAIVED' ? 'Say why the penalty is waived (10 letters or more).' : 'Say why the penalty is less than the law’s amount (10 letters or more).');
      return;
    }
    this.busy.set(true);
    this.error.set('');
    this.grv.post<GrvGuaranteeCase>(`/guarantee/cases/${this.case().id}/decide`, {
      decision: this.decision, amount: this.decision === 'IMPOSED' ? this.amount : null, reason: this.reason.trim() || null, orderRef: this.orderRef.trim() || null,
    }).subscribe({
      next: (c) => { this.busy.set(false); this.saved.emit(c); },
      error: (e) => { this.busy.set(false); this.error.set(`Not saved: ${grvErrorText(e)}`); },
    });
  }
}
