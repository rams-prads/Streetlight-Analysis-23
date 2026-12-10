import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlVendAction } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { dateText, moneyWhole } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

/** Takes a street vending fine at the licensing counter: a receipt, the fine posted to Finance, and cash into the day-end close. */
@Component({
  selector: 'app-trl-vend-pay',
  standalone: true,
  imports: [FormsModule, ConfirmationComponent, SidePanelComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Take a fine" (closed)="closed.emit()">
      @if (action(); as a) {
        <div class="trl-panel">
          <p class="trl-now-line">{{ money(a.amount) }} from {{ a.vendorName }}</p>
          <p class="trl-note">{{ a.reason }}, {{ a.place }}, {{ date(a.on) }}. Record <span class="pj-mono">{{ a.refNo }}</span>.</p>
          @if (receipt()) {
            <pj-confirmation heading="Fine paid" refLabel="Receipt number" [reference]="receipt()"><p>{{ message() }}</p></pj-confirmation>
          } @else {
            <fieldset class="trl-fieldset">
              <legend>How the vendor pays</legend>
              <div class="trl-quick" role="radiogroup">
                @for (m of modes; track m.value) {
                  <button type="button" role="radio" [attr.aria-checked]="mode === m.value" [attr.aria-pressed]="mode === m.value" (click)="mode = m.value">{{ m.label }}</button>
                }
              </div>
            </fieldset>
            @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
          }
        </div>
      }
      <div pjPanelFoot class="trl-foot">
        @if (!receipt() && action()) { <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="pay()">Take {{ money(action()!.amount) }}</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlVendPayComponent {
  readonly open = input(false);
  readonly action = input<TrlVendAction | null>(null);
  readonly closed = output<void>();
  readonly paid = output<void>();
  private trl = inject(TrlService);
  readonly modes = [{ value: 'CASH', label: 'Cash' }, { value: 'UPI', label: 'UPI' }, { value: 'CARD', label: 'Card' }];
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly receipt = signal('');
  readonly message = signal('');
  readonly money = moneyWhole;
  readonly date = dateText;
  mode = 'CASH';
  private key = '';

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.receipt.set('');
        this.problem.set('');
        this.mode = 'CASH';
        this.key = crypto.randomUUID().replace(/-/g, '');
      });
    });
  }

  pay(): void {
    const a = this.action();
    if (!a) return;
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ receiptNo: string; message: string }>(`/vending/actions/${encodeURIComponent(a.refNo)}/pay`, { mode: this.mode, idempotencyKey: this.key }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.receipt.set(r.receiptNo);
        this.message.set(r.message);
        this.paid.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
