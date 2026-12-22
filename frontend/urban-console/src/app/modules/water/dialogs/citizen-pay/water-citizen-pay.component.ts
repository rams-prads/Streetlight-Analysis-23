import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterReceipt } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { OweComponent } from '../../../../shared/citizen/citizen-ui.components';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, ErrorSummaryComponent, FieldComponent, PjFormError, PjSummaryRow, SummaryListComponent } from '../../../../shared/ui';
import { GrvRateComponent } from '../../../grievance/parts/grv-rate.component';
import { PtxOutcome, PtxOutcomeComponent } from '../../../property-tax/shared/ptx-register';
import { WaterDocumentComponent } from '../../water-document.component';
import { errorText } from '../../water-utils';

/**
 * Pay my bill (one page, spec 7.3): what is owed and what it is made of, the amount to pay, the payment gateway, and the
 * confirmation panel with the receipt number. Outcomes stay on the page: money is never announced in a toast.
 */
@Component({
  selector: 'app-water-citizen-pay',
  standalone: true,
  imports: [FormsModule, OweComponent, ConfirmationComponent, ErrorSummaryComponent, FieldComponent, SummaryListComponent, PtxOutcomeComponent,
    WaterDocumentComponent, GrvRateComponent],
  host: { class: 'pj-citizen-section' },
  template: `
    <app-ptx-outcome [outcome]="notice()" (dismiss)="notice.set(null)" />
    @if (receipt(); as r) {
      @if (showReceipt()) {
        <button type="button" class="pj-link pj-citizen-back" (click)="showReceipt.set(false)">{{ L('Back', 'వెనక్కి') }}</button>
        <app-water-document kind="RECEIPT" [receipt]="r"></app-water-document>
      } @else {
        <pj-confirmation [heading]="L('Payment received', 'చెల్లింపు అందింది')" [refLabel]="L('Your receipt number', 'మీ రసీదు సంఖ్య')" [reference]="r.receiptNo">
          <p>{{ paidText() }}</p>
          <div class="pj-btn-row">
            <button type="button" class="pj-btn pj-btn-main" (click)="showReceipt.set(true)">{{ L('See the receipt', 'రసీదు చూడండి') }}</button>
            <button type="button" class="pj-btn pj-btn-secondary" (click)="home.emit()">{{ L('Back to my connection', 'నా కనెక్షన్‌కు తిరిగి') }}</button>
          </div>
          <app-grv-rate kind="PAYMENT" [reference]="r.receiptNo" [question]="L('How was paying today?', 'ఈ రోజు చెల్లింపు ఎలా జరిగింది?')" />
        </pj-confirmation>
      }
    } @else if (order(); as o) {
      <section class="pj-citizen-card">
        <h2 class="pj-heading">{{ L('Confirm your payment', 'మీ చెల్లింపును నిర్ధారించండి') }}</h2>
        <p class="pj-citizen-note">Stand-in payment gateway in this release. Order {{ o.orderId }}.</p>
        <div class="pj-btn-row">
          <button type="button" class="pj-btn pj-btn-main" (click)="confirm('SUCCESS')" [disabled]="busy()" [attr.aria-busy]="busy()">{{ L('Pay', 'చెల్లించండి') }} {{ exact(o.amount) }}</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="confirm('FAILURE')" [disabled]="busy()">{{ L('Cancel', 'రద్దు') }}</button>
        </div>
      </section>
    } @else {
      <pj-owe [label]="due() > 0 ? L('You owe', 'మీరు చెల్లించాల్సింది') : L('Nothing to pay', 'చెల్లించాల్సింది లేదు')" [amount]="due()" />
      @if (due() > 0) {
        <div class="pj-cols even">
        <section class="pj-citizen-card"><h2 class="pj-heading">{{ L('What it is made of', 'ఇందులో ఏముంది') }}</h2><pj-summary-list [rows]="makeUp()" /></section>
        <form class="pj-citizen-card" (submit)="$event.preventDefault(); start()" novalidate>
          <pj-error-summary [errors]="errors()" />
          <pj-field [label]="L('Amount to pay (₹)', 'చెల్లించే మొత్తం (₹)')" [hint]="L('You can pay part of it', 'కొంత భాగం చెల్లించవచ్చు')" [error]="errors()[0]?.text || ''">
            <input id="pay-amount" class="pj-input short" name="amount" type="number" min="1" step="0.01" inputmode="decimal" [(ngModel)]="amount" />
          </pj-field>
          <div class="pj-btn-row">
            <button type="submit" class="pj-btn pj-btn-main" [disabled]="busy()" [attr.aria-busy]="busy()">{{ L('Pay', 'చెల్లించండి') }} {{ amount > 0 ? exact(+amount) : '' }}</button>
          </div>
          <p class="pj-muted">{{ L('UPI, cards, net banking and BBPS apps go through the payment gateway.', 'UPI, కార్డులు, నెట్ బ్యాంకింగ్, BBPS యాప్‌లు చెల్లింపు గేట్‌వే ద్వారా.') }}</p>
        </form>
        </div>
      } @else {
        <div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-secondary" (click)="home.emit()">{{ L('Back to my connection', 'నా కనెక్షన్‌కు తిరిగి') }}</button></div>
      }
    }
  `,
})
export class WaterCitizenPayComponent implements OnInit {
  readonly account = input.required<any>();
  /** Money was taken: the account on screen is out of date. */
  readonly paid = output<void>();
  readonly home = output<void>();
  private water = inject(WaterService);
  readonly i18n = inject(WaterI18nService);
  readonly exact = moneyExact;

  amount = 0;
  readonly order = signal<any>(null);
  readonly receipt = signal<WaterReceipt | null>(null);
  readonly showReceipt = signal(false);
  readonly notice = signal<PtxOutcome | null>(null);
  readonly errors = signal<PjFormError[]>([]);
  readonly busy = signal(false);

  readonly due = computed<number>(() => Math.max(0, this.account().dues.netPayable));

  ngOnInit(): void {
    this.amount = this.due();
  }

  L(en: string, te: string): string {
    return this.i18n.lang() === 'te' ? te : en;
  }

  makeUp(): PjSummaryRow[] {
    const d = this.account().dues;
    const rows: PjSummaryRow[] = [
      { label: this.L('This bill', 'ఈ బిల్లు'), value: moneyExact(d.current) },
      { label: this.L('Older dues', 'పాత బకాయి'), value: moneyExact(d.arrears) },
    ];
    if (d.penalty + d.fees > 0) rows.push({ label: this.L('Late fee and charges', 'ఆలస్య రుసుము, ఛార్జీలు'), value: moneyExact(d.penalty + d.fees) });
    if (d.advanceHeld > 0) rows.push({ label: this.L('Paid in advance', 'ముందుగా చెల్లించింది'), value: moneyExact(d.advanceHeld) });
    return rows;
  }

  paidText(): string {
    const amount = moneyExact((this.receipt() as any)?.amount);
    return this.L(`${amount} paid. The receipt number is also sent to your mobile by SMS.`, `${amount} చెల్లించారు. రసీదు సంఖ్య SMS ద్వారా కూడా పంపబడింది.`);
  }

  start(): void {
    const value = Number(this.amount);
    if (!(value > 0)) {
      this.errors.set([{ fieldId: 'pay-amount', text: this.L('Enter an amount above zero', 'సున్నా కంటే ఎక్కువ మొత్తం నమోదు చేయండి') }]);
      return;
    }
    this.errors.set([]);
    this.notice.set(null);
    this.busy.set(true);
    this.water.post<any>('/payments/online/initiate', { consumerNo: this.account().consumerNo, amount: value, channel: 'PORTAL' }).subscribe({
      next: (o) => {
        this.busy.set(false);
        this.order.set(o);
      },
      error: (e) => {
        this.busy.set(false);
        this.notice.set({ tone: 'error', text: `The payment was not started: ${errorText(e)}` });
      },
    });
  }

  confirm(outcome: 'SUCCESS' | 'FAILURE'): void {
    this.busy.set(true);
    this.water.post<any>('/payments/online/stub-gateway', { orderId: this.order().orderId, outcome }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.order.set(null);
        if (r.receipt) {
          this.receipt.set(r.receipt);
          this.paid.emit();
        } else {
          this.notice.set({ tone: 'warn', text: this.L('The payment did not go through. No money was taken. You can try again.', 'చెల్లింపు జరగలేదు. డబ్బు తీసుకోలేదు. మళ్లీ ప్రయత్నించవచ్చు.') });
        }
      },
      error: (e) => {
        this.busy.set(false);
        this.notice.set({ tone: 'error', text: `The payment could not be confirmed: ${errorText(e)}. Check your receipts before paying again.` });
      },
    });
  }
}
