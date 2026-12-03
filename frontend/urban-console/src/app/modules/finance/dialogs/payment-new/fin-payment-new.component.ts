import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinPayable, FinPayingBank, FinPayment } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, PjPage, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';

/** Prepares a payment order for the things chosen, from one bank account of their fund. */
@Component({
  selector: 'app-fin-payment-new',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, ConfirmationComponent],
  template: `
    <pj-side-panel [open]="open()" heading="New payment order" (closed)="closed.emit()">
      @if (made(); as p) {
        <pj-confirmation heading="Sent for approval" refLabel="Payment order" [reference]="p.paymentNo">
          <p>{{ money(p.total) }} to {{ p.payees }}. Someone else approves it before it goes to the bank.</p>
        </pj-confirmation>
      } @else {
        <form class="pj-form-stack" id="fin-pay" (submit)="$event.preventDefault(); save()" novalidate>
          @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
          <ul class="fin-panel-lines">
            @for (x of items(); track x.refId) {
              <li><div><b>{{ x.payee }}</b><span class="fin-note">{{ x.reference }}</span></div><div class="fin-panel-amount">{{ money(x.amount) }}</div></li>
            }
            <li><div><b>Total</b></div><div class="fin-panel-amount">{{ money(total()) }}</div></li>
          </ul>
          <pj-field label="Pay from">
            <select class="pj-input" name="bank" [(ngModel)]="bankId">
              @for (b of banks(); track b.id) { <option [value]="b.id">{{ b.label }} · {{ money(b.free) }} free</option> } @empty { <option value="">No bank account in this fund</option> }
            </select>
          </pj-field>
          <pj-field label="How">
            <select class="pj-input" name="mode" [(ngModel)]="mode"><option value="E_PAYMENT">e-payment</option><option value="TREASURY">Through the treasury</option><option value="CHEQUE">Cheque</option></select>
          </pj-field>
          @if (mode === 'CHEQUE') { <pj-field label="Cheque number"><input class="pj-input pj-mono" name="cheque" maxlength="60" [(ngModel)]="instrumentNo" /></pj-field> }
          <pj-field label="Narration"><input class="pj-input" name="narration" maxlength="500" [(ngModel)]="narration" /></pj-field>
          @for (x of needing(); track x.refId) {
            <fieldset class="pj-form-stack fin-ask">
              <legend>Who receives {{ x.reference }}</legend>
              <pj-field label="Name"><input class="pj-input" [name]="'n' + x.refId" maxlength="150" [(ngModel)]="payee[x.refId].payeeName" /></pj-field>
              @if (x.kind === 'REFUND' && mode !== 'CHEQUE') {
                <pj-field label="Account number"><input class="pj-input pj-mono" [name]="'a' + x.refId" maxlength="30" inputmode="numeric" [(ngModel)]="payee[x.refId].accountNumber" /></pj-field>
                <pj-field label="IFSC"><input class="pj-input pj-mono" [name]="'i' + x.refId" maxlength="11" [(ngModel)]="payee[x.refId].ifsc" /></pj-field>
              }
            </fieldset>
          }
        </form>
      }
      <div pjPanelFoot class="fin-foot">
        @if (!made()) { <button type="submit" form="fin-pay" class="pj-btn pj-btn-main" [disabled]="busy() || !bankId">Send for approval</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinPaymentNewComponent {
  readonly open = input(false);
  readonly items = input<FinPayable[]>([]);
  readonly closed = output<void>();
  readonly saved = output<FinPayment>();

  private fin = inject(FinService);
  readonly banks = signal<FinPayingBank[]>([]);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly made = signal<FinPayment | null>(null);
  readonly total = computed(() => Math.round(this.items().reduce((s, x) => s + x.amount, 0) * 100) / 100);
  readonly needing = computed(() => this.items().filter((x) => x.needsPayee));
  payee: Record<string, { payeeName: string; accountNumber: string; ifsc: string }> = {};
  bankId = '';
  mode = 'E_PAYMENT';
  instrumentNo = '';
  narration = '';
  money = moneyExact;

  constructor() {
    effect(() => {
      if (!this.open()) return;
      untracked(() => {
        this.made.set(null);
        this.problem.set('');
        this.mode = 'E_PAYMENT';
        this.instrumentNo = '';
        const items = this.items();
        this.narration = items.length === 1 ? `${items[0].reference}: ${items[0].detail}`.slice(0, 500) : `${items.length} payments`;
        this.payee = Object.fromEntries(items.filter((x) => x.needsPayee)
          .map((x) => [x.refId, { payeeName: x.kind === 'DEDUCTION' ? x.payee : '', accountNumber: '', ifsc: '' }]));
        this.bankId = '';
        this.fin.get<PjPage<FinPayingBank>>('/payments/banks', { limit: 100 }).subscribe({
          next: (p) => {
            this.banks.set(p.items.filter((b) => b.fundId === items[0]?.fundId));
            this.bankId = this.banks()[0]?.id || '';
          },
          error: (e) => this.problem.set(errorText(e)),
        });
      });
    });
  }

  save(): void {
    this.busy.set(true);
    this.problem.set('');
    const items = this.items().map((x) => {
      const p = this.payee[x.refId];
      return { kind: x.kind, refId: x.refId, payeeName: p?.payeeName || null, accountNumber: p?.accountNumber || null, ifsc: p?.ifsc || null };
    });
    this.fin.post<FinPayment>('/payments', { bankAccountId: this.bankId, mode: this.mode, instrumentNo: this.instrumentNo || null, narration: this.narration, items }).subscribe({
      next: (p) => {
        this.busy.set(false);
        this.made.set(p);
        this.saved.emit(p);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
