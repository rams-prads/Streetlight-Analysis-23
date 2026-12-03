import { Component, EventEmitter, Input, OnInit, Output, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ConnectionDetail, WaterAccess, WaterReceipt } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { WaterI18nService } from '../../../../core/services/water-i18n.service';
import { PjMoneyPipe } from '../../../../shared/format/pj-format.pipes';
import { dateText, moneyExact } from '../../../../shared/format/pj-format';
import {
  ConfirmDialogComponent, ErrorSummaryComponent, FieldComponent, PjFormError, PjSummaryRow, SkeletonComponent, SummaryListComponent,
} from '../../../../shared/ui';
import { addressText } from '../connection-panel/connection-panel.component';
import { errorText, newKey, todayIso } from '../../water-utils';

/**
 * Take a payment, second step (WB-30..WB-32; PUROJAS spec 5), as in Property Tax: whose connection, what is owed (exact to the
 * paisa), then how it was paid. Problems are listed in an error summary above the form and next to each field. The request
 * key is fixed when the form opens, so pressing the button twice cannot take the money twice.
 */
@Component({
  selector: 'app-water-payment-form',
  standalone: true,
  imports: [FormsModule, PjMoneyPipe, FieldComponent, SummaryListComponent, SkeletonComponent, ErrorSummaryComponent, ConfirmDialogComponent],
  templateUrl: './water-payment-form.component.html',
})
export class WaterPaymentFormComponent implements OnInit {
  @Input({ required: true }) access!: WaterAccess;
  @Input({ required: true }) consumerNo!: string;
  /** The payment was recorded; the full receipt, ready to print. */
  @Output() done = new EventEmitter<WaterReceipt>();
  /** The person chose another connection. */
  @Output() cancel = new EventEmitter<void>();
  /** The connection could not be opened; what went wrong, to show on the number field. */
  @Output() notFound = new EventEmitter<string>();

  private water = inject(WaterService);
  i18n = inject(WaterI18nService);

  readonly conn = signal<ConnectionDetail | null>(null);
  readonly busy = signal(false);
  readonly errors = signal<PjFormError[]>([]);
  readonly askingExtra = signal(false);
  private readonly key = newKey();

  readonly modes = [
    { value: 'CASH', label: 'Cash' },
    { value: 'CHEQUE', label: 'Cheque' },
    { value: 'DD', label: 'Demand draft' },
    { value: 'UPI', label: 'UPI (QR code)' },
  ];
  form = { amount: 0, paymentMode: 'CASH', channel: 'COUNTER', instrumentNo: '', instrumentBank: '', instrumentDate: todayIso(), payerName: '', payerMobile: '' };

  money = moneyExact;
  address = addressText;

  /** What is owed, line by line; money paid ahead is said in words. */
  readonly owed = computed<PjSummaryRow[]>(() => {
    const d = this.conn()?.dues;
    if (!d) return [];
    const rows: PjSummaryRow[] = [];
    if (d.current > 0) rows.push({ label: 'This bill', value: moneyExact(d.current) });
    if (d.arrears > 0) rows.push({ label: 'Older dues', value: moneyExact(d.arrears) });
    if (d.penalty > 0) rows.push({ label: 'Late fee', value: moneyExact(d.penalty) });
    if (d.fees > 0) rows.push({ label: 'Other charges', value: moneyExact(d.fees) });
    if (d.advanceHeld > 0) rows.push({ label: 'Paid ahead earlier', value: `${moneyExact(d.advanceHeld)} taken off` });
    if (d.lastBillDueDate && d.totalDue > 0) rows.push({ label: 'Pay by', value: dateText(d.lastBillDueDate) });
    return rows;
  });

  ngOnInit(): void {
    const roles = this.access.roles;
    this.form.channel = roles.includes('csc_operator') ? 'CSC' : roles.includes('bill_collector') ? 'FIELD' : 'COUNTER';
    this.water.connection(this.consumerNo).subscribe({
      next: (c) => {
        if (c.status === 'CLOSED') {
          this.notFound.emit(`Connection ${c.consumerNo} is permanently closed, so no payment can be taken on it.`);
          return;
        }
        this.conn.set(c);
        this.consumerNo = c.consumerNo;
        this.form.amount = c.dues.netPayable;
      },
      error: (e) => this.notFound.emit(errorText(e)),
    });
  }

  needsInstrument(): boolean {
    return this.form.paymentMode === 'CHEQUE' || this.form.paymentMode === 'DD';
  }

  /** The error for one field, from the last attempt to record the payment. */
  err(fieldId: string): string {
    return this.errors().find((e) => e.fieldId === fieldId)?.text || '';
  }

  /** How a part payment is used: late fee and charges first, then older dues, then this bill (WB-32). */
  partNote(): string {
    const d = this.conn()?.dues;
    const amount = Number(this.form.amount) || 0;
    if (!d || amount <= 0) return '';
    if (amount >= d.netPayable) return d.netPayable > 0 ? 'Clears everything owed.' : 'Kept for future bills.';
    return `Part payment: ${moneyExact(Math.max(0, d.netPayable - amount))} will still be owed. It clears the late fee and charges first, then older dues, then this bill.`;
  }

  private check(): PjFormError[] {
    const f = this.form;
    const list: PjFormError[] = [];
    if (!(Number(f.amount) > 0)) list.push({ fieldId: 'pay-amount', text: 'Enter the amount received, more than ₹0' });
    if (this.needsInstrument()) {
      const what = f.paymentMode === 'DD' ? 'demand draft' : 'cheque';
      if (!f.instrumentNo.trim()) list.push({ fieldId: 'pay-instrument-no', text: `Enter the ${what} number` });
      if (!f.instrumentBank.trim()) list.push({ fieldId: 'pay-bank', text: `Enter the bank the ${what} is drawn on` });
      if (!f.instrumentDate) list.push({ fieldId: 'pay-instrument-date', text: `Enter the date on the ${what}` });
    }
    if (f.payerMobile && !/^\d{10}$/.test(f.payerMobile.trim())) list.push({ fieldId: 'pay-mobile', text: 'Enter a 10-digit mobile number, or leave it empty' });
    return list;
  }

  pay(): void {
    const problems = this.check();
    this.errors.set(problems);
    if (problems.length) return;
    const owed = this.conn()!.dues.netPayable;
    if (Number(this.form.amount) > owed && owed > 0) {
      this.askingExtra.set(true);
      return;
    }
    this.send();
  }

  send(): void {
    const f = this.form;
    const body: any = { consumerNo: this.consumerNo, amount: Number(f.amount), paymentMode: f.paymentMode, channel: f.channel, idempotencyKey: this.key,
      payerName: f.payerName.trim() || null, payerMobile: f.payerMobile.trim() || null };
    if (this.needsInstrument()) Object.assign(body, { instrumentNo: f.instrumentNo.trim(), instrumentBank: f.instrumentBank.trim(), instrumentDate: f.instrumentDate });
    if (f.paymentMode === 'UPI' && f.instrumentNo.trim()) body.instrumentNo = f.instrumentNo.trim();
    this.busy.set(true);
    this.water.post<WaterReceipt>('/payments', body).subscribe({
      next: (r) =>
        this.water.receipt(r.receiptNo).subscribe({
          next: (full) => {
            this.busy.set(false);
            this.done.emit(full);
          },
          error: () => {
            this.busy.set(false);
            this.done.emit(r);
          },
        }),
      error: (e) => {
        this.busy.set(false);
        // money is never reported in a toast that disappears: the problem stays on the form until it is fixed
        this.errors.set([{ fieldId: 'pay-amount', text: `The payment was not recorded: ${errorText(e)}` }]);
      },
    });
  }
}
