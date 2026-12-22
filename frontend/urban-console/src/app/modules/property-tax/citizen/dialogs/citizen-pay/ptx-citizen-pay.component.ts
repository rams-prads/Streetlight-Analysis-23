import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { switchMap } from 'rxjs';
import { CitizenAccount, Receipt } from '../../../../../core/models/ptx.model';
import { PtxService } from '../../../../../core/services/ptx.service';
import { PtxI18nService } from '../../../../../core/services/ptx-i18n.service';
import { OweComponent } from '../../../../../shared/citizen/citizen-ui.components';
import { moneyExact } from '../../../../../shared/format/pj-format';
import { ConfirmationComponent, ErrorSummaryComponent, FieldComponent, PjFormError, PjSummaryRow, SummaryListComponent } from '../../../../../shared/ui';
import { PtxDocumentComponent } from '../../../shared/ptx-document.component';
import { PtxOutcome, PtxOutcomeComponent } from '../../../shared/ptx-register';
import { GrvRateComponent } from '../../../../grievance/parts/grv-rate.component';
import { errorText } from '../../../ptx-utils';

/**
 * Pay property tax (one page, spec 7.3): what is owed line by line, the amount to pay, and the confirmation panel with the
 * receipt number. The bank page is a stand-in in this release; a fresh order is created for each payment.
 */
@Component({
  selector: 'app-ptx-citizen-pay',
  standalone: true,
  imports: [FormsModule, OweComponent, ConfirmationComponent, ErrorSummaryComponent, FieldComponent, SummaryListComponent, PtxDocumentComponent,
    PtxOutcomeComponent, GrvRateComponent],
  host: { class: 'pj-citizen-section' },
  template: `
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    @if (receipt(); as r) {
      @if (showReceipt()) {
        <button type="button" class="pj-link pj-citizen-back" (click)="showReceipt.set(false)">{{ L('Back', 'వెనక్కి') }}</button>
        <app-ptx-document kind="RECEIPT" [receipt]="r"></app-ptx-document>
      } @else {
        <pj-confirmation [heading]="i18n.t('citizenPaid')" [refLabel]="L('Your receipt number', 'మీ రసీదు సంఖ్య')" [reference]="r.receiptNo">
          <p>{{ paidText() }}</p>
          <div class="pj-btn-row">
            <button type="button" class="pj-btn pj-btn-main" (click)="showReceipt.set(true)">{{ L('See the receipt', 'రసీదు చూడండి') }}</button>
            <button type="button" class="pj-btn pj-btn-secondary" (click)="home.emit()">{{ L('Back to the property', 'ఆస్తికి తిరిగి') }}</button>
          </div>
          <app-grv-rate kind="PAYMENT" [reference]="r.receiptNo" [question]="L('How was paying today?', 'ఈ రోజు చెల్లింపు ఎలా జరిగింది?')" />
        </pj-confirmation>
      }
    } @else {
      @if (account(); as a) {
        <pj-owe [label]="a.noDues ? i18n.t('citizenAllPaid') : L('Amount to clear everything today', 'ఈ రోజు మొత్తం తీర్చడానికి')" [amount]="a.noDues ? 0 : a.payNow"
          [line]="a.saving > 0 ? i18n.t('citizenSaving') + ' ' + exact(a.saving) : ''" />
        @if (!a.noDues) {
          <div class="pj-cols even">
          <section class="pj-citizen-section">
            <h2>{{ i18n.t('citizenWhatYouOwe') }}</h2>
            <pj-summary-list [rows]="lines()" />
          </section>
          <form class="pj-citizen-card" (submit)="$event.preventDefault(); pay()" novalidate>
            <pj-error-summary [errors]="errors()" />
            <pj-field [label]="L('Amount to pay (₹)', 'చెల్లించే మొత్తం (₹)')" [hint]="i18n.t('citizenPayOtherHelp')" [error]="errors()[0]?.text || ''">
              <input id="pay-amount" class="pj-input short" name="amount" type="number" min="1" step="0.01" inputmode="decimal" [(ngModel)]="amount" />
            </pj-field>
            <div class="pj-btn-row">
              <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">
                {{ busy() ? L('Paying…', 'చెల్లిస్తోంది…') : L('Pay', 'చెల్లించండి') + ' ' + (amount > 0 ? exact(+amount) : '') }}
              </button>
            </div>
            <p class="pj-muted">Stand-in payment gateway in this release.</p>
          </form>
          </div>
        } @else {
          <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="home.emit()">{{ L('Back to the property', 'ఆస్తికి తిరిగి') }}</button></div>
        }
      }
    }
  `,
})
export class PtxCitizenPayComponent implements OnInit {
  readonly account = input.required<CitizenAccount>();
  readonly mobile = input.required<string>();
  /** Money was taken: the account and the list of properties are out of date. */
  readonly paid = output<void>();
  readonly home = output<void>();
  private ptx = inject(PtxService);
  readonly i18n = inject(PtxI18nService);
  readonly exact = moneyExact;

  amount = 0;
  readonly receipt = signal<Receipt | null>(null);
  readonly showReceipt = signal(false);
  readonly notice = signal<PtxOutcome | null>(null);
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);

  ngOnInit(): void {
    this.amount = this.account().payNow;
  }

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  /** What is owed, one plain line each; credit and savings are said in words. */
  lines(): PjSummaryRow[] {
    return this.account().explanation.map((l) => ({
      label: this.i18n.lang() === 'te' ? l.te : l.en,
      value: l.amount < 0 ? `${moneyExact(-l.amount)} ${this.L('off', 'తగ్గింపు')}` : moneyExact(l.amount),
    }));
  }

  paidText(): string {
    const amount = moneyExact(this.receipt()?.amount);
    return this.L(`${amount} paid. You can open this receipt again under Bills and receipts.`, `${amount} చెల్లించారు. ఈ రసీదును బిల్లులు, రసీదులు విభాగంలో మళ్లీ చూడవచ్చు.`);
  }

  pay(): void {
    const value = Number(this.amount);
    if (!(value > 0)) {
      this.errors.set([{ fieldId: 'pay-amount', text: this.L('Enter an amount above zero', 'సున్నా కంటే ఎక్కువ మొత్తం నమోదు చేయండి') }]);
      return;
    }
    this.errors.set([]);
    this.notice.set(null);
    this.busy.set(true);
    const upin = this.account().property.upin;
    this.ptx.post<any>('/payments/online/initiate', { upin, amount: value, channel: 'PORTAL' }).pipe(
      switchMap((o) => this.ptx.post<any>('/payments/online/stub-gateway', { orderId: o.orderId, outcome: 'SUCCESS' })),
      switchMap((r) => this.ptx.get<Receipt>(`/citizen/receipt/${encodeURIComponent(r.receipt?.receiptNo)}`, { number: upin, mobile: this.mobile() })),
    ).subscribe({
      next: (full) => {
        this.busy.set(false);
        this.receipt.set(full);
        this.paid.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.notice.set({ tone: 'error', text: `The payment could not be completed: ${errorText(e)}. Check Bills and receipts before paying again.` });
      },
    });
  }
}
