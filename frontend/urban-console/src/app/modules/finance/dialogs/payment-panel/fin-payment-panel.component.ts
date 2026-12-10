import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinPayment } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, PjSummaryRow, SidePanelComponent, SkeletonComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';
import { PAY_MODE, day, errorText, itemTag, paymentTag, saveBlob, todayIso, who } from '../../fin-utils';

/** One payment order: approving it, the file for the bank, and recording what the bank did with each payee. */
@Component({
  selector: 'app-fin-payment-panel',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, SummaryListComponent, TagComponent, FieldComponent, SkeletonComponent, ConfirmationComponent],
  templateUrl: './fin-payment-panel.component.html',
})
export class FinPaymentPanelComponent {
  readonly paymentId = input('');
  readonly open = input(false);
  readonly closed = output<void>();
  readonly changed = output<void>();
  readonly voucher = output<string>();

  private fin = inject(FinService);
  readonly payment = signal<FinPayment | null>(null);
  readonly problem = signal('');
  readonly busy = signal(false);
  /** '' | reject | cancel | paid | failed */
  readonly mode = signal('');
  readonly posted = signal('');
  readonly chosen = signal<Record<string, boolean>>({});
  readonly today = todayIso();
  reason = '';
  utr = '';
  paidOn = todayIso();
  tag = paymentTag;
  itemTag = itemTag;
  money = moneyExact;
  date = day;

  readonly picked = computed(() => (this.payment()?.items || []).filter((i) => i.status === 'PENDING' && this.chosen()[i.id]));
  readonly pickedTotal = computed(() => Math.round(this.picked().reduce((s, i) => s + i.amount, 0) * 100) / 100);

  readonly rows = computed<PjSummaryRow[]>(() => {
    const p = this.payment();
    if (!p) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Total', value: moneyExact(p.total) }, { label: 'From', value: `${p.bankLabel} · ${p.fundCode}` },
      { label: 'How', value: PAY_MODE[p.mode] + (p.instrumentNo ? ` ${p.instrumentNo}` : '') }, { label: 'For', value: p.narration },
      { label: 'Prepared by', value: who(p.preparedBy) },
    ];
    if (p.decidedBy) rows.push({ label: p.status === 'REJECTED' ? 'Refused by' : 'Approved by', value: who(p.decidedBy) });
    if (p.remark) rows.push({ label: 'Remark', value: p.remark });
    return rows;
  });

  constructor() {
    effect(() => {
      const id = this.paymentId();
      const open = this.open();
      untracked(() => {
        if (!open || !id) return;
        this.payment.set(null);
        this.mode.set('');
        this.posted.set('');
        this.problem.set('');
        this.fin.get<FinPayment>(`/payments/${id}`).subscribe({ next: (p) => this.show(p), error: (e) => this.problem.set(errorText(e)) });
      });
    });
  }

  private show(p: FinPayment): void {
    this.payment.set(p);
    this.chosen.set(Object.fromEntries(p.items.filter((i) => i.status === 'PENDING').map((i) => [i.id, true])));
  }

  pick(id: string, on: boolean): void {
    this.chosen.update((c) => ({ ...c, [id]: on }));
  }

  start(mode: string): void {
    this.reason = this.utr = '';
    this.paidOn = todayIso();
    this.posted.set('');
    this.problem.set('');
    this.mode.set(mode);
  }

  private act(path: string, body: any, after?: (p: FinPayment) => void): void {
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<FinPayment>(`/payments/${this.paymentId()}/${path}`, body).subscribe({
      next: (p) => {
        this.busy.set(false);
        this.mode.set('');
        this.show(p);
        after?.(p);
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  approve(): void {
    this.act('approve', {});
  }

  withReason(): void {
    if (this.reason.trim().length < 5) {
      this.problem.set('Say why.');
      return;
    }
    this.act(this.mode(), { reason: this.reason });
  }

  record(paid: boolean): void {
    if (!this.picked().length) {
      this.problem.set('Tick the payees this result is for.');
      return;
    }
    if (!paid && this.reason.trim().length < 3) {
      this.problem.set('Say why the bank did not pay.');
      return;
    }
    this.act('result', { itemIds: this.picked().map((i) => i.id), paid, paidOn: this.paidOn, utr: this.utr || null, failureReason: paid ? null : this.reason },
      (p) => this.posted.set(p.postedVoucherNo || ''));
  }

  file(): void {
    this.fin.download(`/payments/${this.paymentId()}/file`).subscribe({
      next: (b) => saveBlob(b, `${this.payment()!.paymentNo.replace(/\//g, '-')}.csv`),
      error: (e) => this.problem.set(errorText(e)),
    });
  }
}
