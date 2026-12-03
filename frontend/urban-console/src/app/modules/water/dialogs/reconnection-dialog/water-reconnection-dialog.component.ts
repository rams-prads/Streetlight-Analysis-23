import { Component, EventEmitter, HostListener, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterService } from '../../../../core/services/water.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../shared/ui';
import { errorText } from '../../water-utils';

/**
 * Ask for a cut connection to be supplied again (WB-45). If dues and the reconnection fee are still to pay, the order waits
 * for the payment; otherwise the work order goes to the field team at once.
 */
@Component({
  selector: 'app-water-reconnection-dialog',
  standalone: true,
  imports: [FormsModule, FieldComponent, ErrorSummaryComponent],
  template: `
    <div class="ptx-modal-backdrop" (click)="closed.emit(null)"></div>
    <section class="ptx-modal" role="dialog" aria-modal="true" aria-labelledby="wtr-recon-title">
      <div class="ptx-modal-head"><h2 id="wtr-recon-title">Reconnect a connection</h2></div>
      <div class="ptx-modal-body">
        <form class="ptx-modal-form" (submit)="$event.preventDefault(); submit()" novalidate>
          <pj-error-summary [errors]="errors()" />
          <pj-field label="Consumer number" hint="The connection must be disconnected" [error]="err('recon-consumer')">
            <input id="recon-consumer" class="pj-input" name="consumerNo" [(ngModel)]="consumerNo" autocomplete="off" />
          </pj-field>
        </form>
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="submit()" [disabled]="busy()" [attr.aria-busy]="busy()">{{ busy() ? 'Asking…' : 'Ask for reconnection' }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit(null)" [disabled]="busy()">Go back</button>
      </div>
    </section>
  `,
})
export class WaterReconnectionDialogComponent {
  /** The outcome to show on the page, or null when closed without asking. */
  @Output() closed = new EventEmitter<{ tone: 'ok' | 'warn'; text: string } | null>();
  private water = inject(WaterService);

  consumerNo = '';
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
    const no = this.consumerNo.trim().toUpperCase();
    if (!no) {
      this.errors.set([{ fieldId: 'recon-consumer', text: 'Enter the consumer number' }]);
      return;
    }
    this.errors.set([]);
    this.busy.set(true);
    this.water.post<any>(`/connections/${encodeURIComponent(no)}/reconnection`, {}).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.closed.emit(r.status === 'PENDING'
          ? { tone: 'ok', text: `Work order ${r.orderNo} is sent to the field team to reconnect ${no}.` }
          : { tone: 'warn', text: `Order ${r.orderNo} waits for ${moneyExact(r.amountToPay)} (the dues and the reconnection fee). Once paid, the work order goes to the field team.` });
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'recon-consumer', text: `Nothing was asked: ${errorText(e)}` }]);
      },
    });
  }
}
