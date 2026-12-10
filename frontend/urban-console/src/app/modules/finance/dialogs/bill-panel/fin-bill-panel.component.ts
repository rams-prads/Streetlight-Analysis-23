import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinBill } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, PjSummaryRow, SidePanelComponent, SkeletonComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';
import { billTag, day, errorText, who } from '../../fin-utils';

const ACTIONS: Record<string, string> = {
  BILL_ENTERED: 'Entered', BILL_CHANGED: 'Changed', BILL_SENT: 'Sent for pre-audit', BILL_PASSED: 'Passed', BILL_RETURNED: 'Sent back',
  BILL_DISCARDED: 'Discarded', BILL_CANCELLED: 'Cancelled',
};

/** One bill: what is claimed and deducted, the pre-audit before passing it, and where its payment stands. */
@Component({
  selector: 'app-fin-bill-panel',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, SummaryListComponent, TagComponent, FieldComponent, SkeletonComponent, ConfirmationComponent],
  templateUrl: './fin-bill-panel.component.html',
})
export class FinBillPanelComponent {
  readonly billId = input('');
  readonly open = input(false);
  readonly closed = output<void>();
  readonly changed = output<void>();
  readonly edit = output<string>();
  readonly voucher = output<string>();

  private fin = inject(FinService);
  readonly bill = signal<FinBill | null>(null);
  readonly problem = signal('');
  readonly busy = signal(false);
  /** '' | pass | return | discard */
  readonly asking = signal('');
  readonly justPassed = signal(false);
  readonly ticked = signal<Record<string, boolean>>({});
  reason = '';
  tag = billTag;
  money = moneyExact;
  date = day;
  by = who;
  action = (a: string) => ACTIONS[a] || a;

  readonly allTicked = computed(() => (this.bill()?.checklist || []).every((c) => this.ticked()[c]));

  readonly rows = computed<PjSummaryRow[]>(() => {
    const b = this.bill();
    if (!b) return [];
    const rows: PjSummaryRow[] = [
      { label: 'To pay the payee', value: moneyExact(b.net) }, { label: 'Payee', value: b.vendorName }, { label: 'Kind', value: b.typeName },
      { label: 'For', value: b.narration }, { label: 'Invoice', value: `${b.invoiceNo} of ${day(b.invoiceDate)}` },
      { label: 'Received', value: day(b.receivedDate) }, { label: 'Fund', value: b.fundName },
    ];
    if (b.order) rows.push({ label: 'Against order', value: `${b.order.number} · ${b.order.reference}` });
    if (b.grnRef) rows.push({ label: 'Goods received note', value: b.grnRef });
    if (b.documentRef) rows.push({ label: 'File reference', value: b.documentRef });
    rows.push({ label: 'Entered by', value: who(b.preparedBy) });
    if (b.passedBy) rows.push({ label: 'Passed by', value: who(b.passedBy) });
    if (b.adjustReason) rows.push({ label: 'Figures changed because', value: b.adjustReason });
    if (b.overBudgetReason) rows.push({ label: 'Beyond the budget because', value: b.overBudgetReason });
    return rows;
  });

  constructor() {
    effect(() => {
      const id = this.billId();
      const open = this.open();
      untracked(() => {
        if (!open || !id) return;
        this.bill.set(null);
        this.asking.set('');
        this.justPassed.set(false);
        this.problem.set('');
        this.fin.get<FinBill>(`/bills/${id}`).subscribe({ next: (b) => this.bill.set(b), error: (e) => this.problem.set(errorText(e)) });
      });
    });
  }

  paymentLine(): string {
    const p = this.bill()?.payment;
    if (!p) return '';
    if (p.item === 'PAID') return `Paid on ${day(p.paidOn)}, bank reference ${p.utr}.`;
    if (p.item === 'FAILED') return `The bank did not pay: ${p.failureReason}. The bill waits to be paid again.`;
    if (p.item === 'PENDING') return p.status === 'APPROVED' ? 'The payment order is approved and with the bank.' : 'On a payment order waiting for approval.';
    return '';
  }

  startPass(): void {
    this.ticked.set({});
    this.reason = '';
    this.problem.set('');
    this.asking.set('pass');
  }

  tick(item: string, on: boolean): void {
    this.ticked.update((t) => ({ ...t, [item]: on }));
  }

  private act(path: string, body: any, after?: () => void): void {
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<FinBill>(`/bills/${this.billId()}/${path}`, body).subscribe({
      next: (b) => {
        this.busy.set(false);
        this.asking.set('');
        this.bill.set(b);
        after?.();
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  pass(): void {
    if (!this.allTicked()) {
      this.problem.set('Confirm every pre-audit point first.');
      return;
    }
    const confirmed = this.bill()!.checklist;
    this.act('pass', { confirmed, remark: this.reason || null }, () => this.justPassed.set(true));
  }

  sendBack(): void {
    if (this.reason.trim().length < 5) {
      this.problem.set('Say what needs correcting.');
      return;
    }
    this.act('return', { reason: this.reason });
  }

  submit(): void {
    this.act('submit', {});
  }

  discard(): void {
    this.act('discard', {});
  }
}
