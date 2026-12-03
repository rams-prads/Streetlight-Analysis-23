import { Component, EventEmitter, HostListener, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterService } from '../../../../core/services/water.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../shared/ui';
import { errorText } from '../../water-utils';

/**
 * Ask for a refund of money paid in excess, or of the security deposit (WB-34, WB-35). It goes to the approvals list; no
 * money moves until it is approved. Replaces the old chain of prompts.
 */
@Component({
  selector: 'app-water-refund-dialog',
  standalone: true,
  imports: [FormsModule, FieldComponent, ErrorSummaryComponent],
  template: `
    <div class="ptx-modal-backdrop" (click)="closed.emit(null)"></div>
    <section class="ptx-modal" role="dialog" aria-modal="true" aria-labelledby="wtr-refund-title">
      <div class="ptx-modal-head"><h2 id="wtr-refund-title">Ask for a refund</h2></div>
      <div class="ptx-modal-body">
        <form class="ptx-modal-form" (submit)="$event.preventDefault(); submit()" novalidate>
          <pj-error-summary [errors]="errors()" />
          <p class="ptx-muted">No money moves until the approver agrees.</p>
          <pj-field label="Consumer number" [error]="err('refund-consumer')">
            <input id="refund-consumer" class="pj-input" name="consumerNo" [(ngModel)]="form.consumerNo" autocomplete="off" />
          </pj-field>
          <fieldset class="pj-choices">
            <legend>What is refunded</legend>
            <label class="pj-choice"><input type="radio" name="refundType" value="EXCESS_PAYMENT" [(ngModel)]="form.refundType" /><span>Money paid over what was owed</span></label>
            <label class="pj-choice"><input type="radio" name="refundType" value="DEPOSIT" [(ngModel)]="form.refundType" /><span>The security deposit</span></label>
          </fieldset>
          @if (form.refundType === 'DEPOSIT') {
            <fieldset class="pj-choices">
              <legend>How</legend>
              <label class="pj-choice"><input type="radio" name="mode" value="PAY" [(ngModel)]="form.mode" /><span>Pay it back</span></label>
              <label class="pj-choice"><input type="radio" name="mode" value="ADJUST" [(ngModel)]="form.mode" /><span>Set it against the dues</span></label>
            </fieldset>
          }
          <pj-field label="Amount (₹)" [error]="err('refund-amount')">
            <input id="refund-amount" class="pj-input short" type="number" min="0.01" step="0.01" inputmode="decimal" name="amount" [(ngModel)]="form.amount" />
          </pj-field>
          <pj-field label="Reason" hint="The approver reads this" [error]="err('refund-reason')">
            <textarea id="refund-reason" class="pj-input" rows="2" name="reason" [(ngModel)]="form.reason"></textarea>
          </pj-field>
        </form>
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="submit()" [disabled]="busy()" [attr.aria-busy]="busy()">{{ busy() ? 'Sending…' : 'Send for approval' }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit(null)" [disabled]="busy()">Go back</button>
      </div>
    </section>
  `,
})
export class WaterRefundDialogComponent {
  /** The outcome to show on the page once sent, or null when closed without sending. */
  @Output() closed = new EventEmitter<string | null>();
  private water = inject(WaterService);

  form: any = { consumerNo: '', refundType: 'EXCESS_PAYMENT', mode: 'PAY', amount: null, reason: '' };
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);

  @HostListener('document:keydown.escape')
  onEscape(): void {
    if (!this.busy()) this.closed.emit(null);
  }

  err(fieldId: string): string {
    return this.errors().find((e) => e.fieldId === fieldId)?.text || '';
  }

  submit(): void {
    const f = this.form;
    const amount = Number(f.amount);
    const no = (f.consumerNo || '').trim().toUpperCase();
    const list: PjFormError[] = [];
    if (!no) list.push({ fieldId: 'refund-consumer', text: 'Enter the consumer number' });
    if (!(amount > 0)) list.push({ fieldId: 'refund-amount', text: 'Enter the amount to refund' });
    if ((f.reason || '').trim().length < 5) list.push({ fieldId: 'refund-reason', text: 'Give the reason (5 letters or more)' });
    this.errors.set(list);
    if (list.length) return;
    this.busy.set(true);
    const mode = f.refundType === 'DEPOSIT' ? f.mode : 'PAY';
    this.water.post<any>(`/connections/${encodeURIComponent(no)}/refunds`, { refundType: f.refundType, mode, amount, reason: f.reason.trim() }).subscribe({
      next: () => {
        this.busy.set(false);
        this.closed.emit(`A refund of ${moneyExact(amount)} for ${no} is sent for approval.`);
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'refund-consumer', text: `The request was not sent: ${errorText(e)}` }]);
      },
    });
  }
}
