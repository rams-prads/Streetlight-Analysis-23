import { Component, EventEmitter, Input, OnInit, Output, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Payable, PropertyDetail, PtxAccess, Receipt } from '../../../../../core/models/ptx.model';
import { PtxService } from '../../../../../core/services/ptx.service';
import { PtxI18nService } from '../../../../../core/services/ptx-i18n.service';
import { PjMoneyPipe } from '../../../../../shared/format/pj-format.pipes';
import { dateText, moneyExact } from '../../../../../shared/format/pj-format';
import {
  ConfirmDialogComponent, ErrorSummaryComponent, FieldComponent, PjFormError, PjSummaryRow, SkeletonComponent, SummaryListComponent,
} from '../../../../../shared/ui';
import { errorText, newKey, todayIso } from '../../../ptx-utils';

/**
 * Take a payment, second step (PT-31..PT-33, PT-39; PUROJAS spec 5): who is paying for which property, what is owed and any
 * scheme saving (exact to the paisa), then how it was paid. Problems are listed in an error summary above the form and next to
 * each field. The request key is fixed when the form opens, so pressing the button twice cannot take the money twice.
 */
@Component({
  selector: 'app-payment-form',
  standalone: true,
  imports: [FormsModule, PjMoneyPipe, FieldComponent, SummaryListComponent, SkeletonComponent, ErrorSummaryComponent, ConfirmDialogComponent],
  templateUrl: './payment-form.component.html',
})
export class PaymentFormComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  @Input({ required: true }) upin!: string;
  /** The payment was recorded; the full receipt, ready to print. */
  @Output() done = new EventEmitter<Receipt>();
  /** The person chose another property. */
  @Output() cancel = new EventEmitter<void>();
  /** The property could not be opened; what went wrong, to show on the number field. */
  @Output() notFound = new EventEmitter<string>();

  private ptx = inject(PtxService);
  i18n = inject(PtxI18nService);

  readonly property = signal<PropertyDetail | null>(null);
  readonly quote = signal<Payable | null>(null);
  readonly busy = signal(false);
  readonly errors = signal<PjFormError[]>([]);
  readonly askingExtra = signal(false);
  private readonly key = newKey();

  readonly modes = [
    { value: 'CASH', label: 'Cash' },
    { value: 'CHEQUE', label: 'Cheque' },
    { value: 'DD', label: 'Demand draft' },
    { value: 'UPI', label: 'UPI (QR code)' },
    { value: 'POS', label: 'Card (card machine)' },
  ];
  form = { amount: 0, paymentMode: 'CASH', channel: 'COUNTER', instrumentNo: '', instrumentBank: '', instrumentDate: todayIso(), payerName: '', payerMobile: '' };

  money = moneyExact;

  /** What is owed, line by line; savings and money paid ahead are said in words. */
  readonly owed = computed<PjSummaryRow[]>(() => {
    const p = this.property();
    const q = this.quote();
    if (!p || !q) return [];
    const d = p.dues;
    const rows: PjSummaryRow[] = [];
    if (d.current > 0) rows.push({ label: 'This half-year', value: moneyExact(d.current) });
    if (d.arrears > 0) rows.push({ label: 'Older dues', value: moneyExact(d.arrears) });
    if (d.interest > 0) rows.push({ label: 'Interest for late payment', value: moneyExact(d.interest) });
    if (d.fees > 0) rows.push({ label: 'Fees', value: moneyExact(d.fees) });
    if (q.advanceHeld > 0) rows.push({ label: 'Paid ahead earlier', value: `${moneyExact(q.advanceHeld)} taken off` });
    for (const s of q.schemes) {
      rows.push({ label: `${this.i18n.name(s)} (until ${dateText(s.until)})`, value: `${moneyExact(s.benefit)} taken off` });
    }
    if (d.lastDueDate && d.totalDue > 0) rows.push({ label: 'Pay by', value: dateText(d.lastDueDate) });
    return rows;
  });

  ngOnInit(): void {
    const roles = this.access.roles;
    this.form.channel = roles.includes('csc_operator') ? 'CSC' : roles.includes('bill_collector') ? 'FIELD' : 'COUNTER';
    this.ptx.property(this.upin).subscribe({
      next: (p) => {
        this.property.set(p);
        this.upin = p.upin;
        this.ptx.payable(p.upin).subscribe({
          next: (q) => {
            this.quote.set(q);
            this.form.amount = q.payToClearAll;
          },
          error: (e) => this.notFound.emit(errorText(e)),
        });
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

  /** How a part payment is used, in the order the city has set: interest and fees, then older tax, then this half-year. */
  partNote(): string {
    const q = this.quote();
    const amount = Number(this.form.amount) || 0;
    if (!q) return '';
    if (amount >= q.payToClearAll) return q.saving > 0 ? `Clears everything, with the scheme saving of ${moneyExact(q.saving)}.` : 'Clears everything owed.';
    const extra = q.saving > 0 ? ' Paying less than the full amount means the scheme saving does not apply.' : '';
    return `Part payment: ${moneyExact(Math.max(0, q.totalDue - amount))} will still be owed.${extra}`;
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
    if (f.paymentMode === 'POS' && !f.instrumentNo.trim()) list.push({ fieldId: 'pay-rrn', text: "Enter the approval code from the card machine's slip" });
    if (f.payerMobile && !/^\d{10}$/.test(f.payerMobile.trim())) list.push({ fieldId: 'pay-mobile', text: 'Enter a 10-digit mobile number, or leave it empty' });
    return list;
  }

  pay(): void {
    const problems = this.check();
    this.errors.set(problems);
    if (problems.length) return;
    const q = this.quote()!;
    if (Number(this.form.amount) > q.payToClearAll && q.payToClearAll > 0) {
      this.askingExtra.set(true);
      return;
    }
    this.send();
  }

  send(): void {
    const f = this.form;
    const body: any = { upin: this.upin, amount: Number(f.amount), paymentMode: f.paymentMode, channel: f.channel, idempotencyKey: this.key,
      payerName: f.payerName.trim() || null, payerMobile: f.payerMobile.trim() || null };
    if (this.needsInstrument()) Object.assign(body, { instrumentNo: f.instrumentNo.trim(), instrumentBank: f.instrumentBank.trim(), instrumentDate: f.instrumentDate });
    if ((f.paymentMode === 'UPI' || f.paymentMode === 'POS') && f.instrumentNo.trim()) body.instrumentNo = f.instrumentNo.trim();
    this.busy.set(true);
    this.ptx.post<Receipt>('/payments', body).subscribe({
      next: (r) =>
        this.ptx.get<Receipt>(`/receipts/${encodeURIComponent(r.receiptNo)}`).subscribe({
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
