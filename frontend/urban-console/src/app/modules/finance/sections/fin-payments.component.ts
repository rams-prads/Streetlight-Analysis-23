import { Component, OnInit, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { tap } from 'rxjs/operators';
import { FinAccess, FinDeductionEntry, FinPayKind, FinPayable, FinPaymentRow } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe, PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import { moneyExact } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinPaymentNewComponent } from '../dialogs/payment-new/fin-payment-new.component';
import { FinPaymentPanelComponent } from '../dialogs/payment-panel/fin-payment-panel.component';
import { FinVoucherPanelComponent } from '../dialogs/voucher-panel/fin-voucher-panel.component';
import { errorText, paymentTag, saveBlob } from '../fin-utils';
import { FinTabsComponent } from './fin-tabs.component';

/** Payments (FIN-F13) and what was deducted (FIN-F12): choose what to pay, follow the orders, and see what government is owed. */
@Component({
  selector: 'app-fin-payments',
  standalone: true,
  imports: [IconComponent, PjDatePipe, PjMoneyPipe, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent,
    ErrorStateComponent, TagComponent, PtxOutcomeComponent, FinTabsComponent, FinPaymentNewComponent, FinPaymentPanelComponent, FinVoucherPanelComponent],
  templateUrl: './fin-payments.component.html',
})
export class FinPaymentsComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  private fin = inject(FinService);
  private route = inject(ActivatedRoute);

  readonly tab = signal('waiting');
  readonly kind = signal('BILL');
  readonly counts = signal<Record<string, number>>({});
  readonly chosen = signal<FinPayable[]>([]);
  readonly newOpen = signal(false);
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly voucherId = signal('');
  readonly voucherOpen = signal(false);

  readonly tabs = [{ id: 'waiting', label: 'To pay' }, { id: 'orders', label: 'Payment orders' }, { id: 'deductions', label: 'Deductions' }];
  /** The kinds the registers add (salaries, loans, GST) get a tab only while something is waiting there. */
  readonly kinds = computed(() => [
    ['BILL', 'Bills'], ['ADVANCE', 'Advances'], ['DEDUCTION', 'Tax and cess deducted'], ['REFUND', 'Module refunds'],
    ['SALARY', 'Salaries'], ['PAYDED', 'Payroll deductions'], ['STAFFDUE', 'Pension and leave'], ['LOANPRIN', 'Loan instalments'], ['LOANINT', 'Loan interest'], ['GSTTAX', 'GST'],
    ['BONDINT', 'Bond interest'], ['BONDPRIN', 'Bond redemption'], ['LABCESS', 'Labour cess'],
  ].map(([id, label], i) => ({ id, label, count: this.counts()[id], always: i < 4 })).filter((k) => k.always || k.count || k.id === this.kind()));
  readonly chosenTotal = computed(() => Math.round(this.chosen().reduce((s, x) => s + x.amount, 0) * 100) / 100);

  readonly statusOptions = [{ value: '', label: 'Any' }, { value: 'PREPARED', label: 'Waiting for approval' }, { value: 'APPROVED', label: 'With the bank' }, { value: 'COMPLETED', label: 'Completed' }, { value: 'REJECTED', label: 'Refused' }, { value: 'CANCELLED', label: 'Cancelled' }];
  readonly categoryOptions = [{ value: '', label: 'Any' }, { value: 'INCOME_TAX', label: 'Income tax' }, { value: 'GST_TDS', label: 'GST at source' }, { value: 'LABOUR_CESS', label: 'Labour cess' }, { value: 'RETENTION', label: 'Retention money' }, { value: 'OTHER', label: 'Other recoveries' }];

  readonly waiting = new PjRegister<FinPayable>(
    (q) => this.fin.get<PjPage<FinPayable> & { counts: Record<string, number> }>('/payables', { ...q, kind: this.kind() }).pipe(tap((p) => this.counts.set(p.counts))), {});
  readonly orders = new PjRegister<FinPaymentRow, { status: string }>((q) => this.fin.get<PjPage<FinPaymentRow>>('/payments', q), { status: '' },
    { status: (v) => this.statusOptions.find((o) => o.value === v)?.label || v });
  readonly deductions = new PjRegister<FinDeductionEntry, { category: string }>((q) => this.fin.get<PjPage<FinDeductionEntry>>('/deductions', q), { category: '' },
    { category: (v) => this.categoryOptions.find((o) => o.value === v)?.label || v });

  tagOf = paymentTag;
  money = moneyExact;

  constructor() {
    effect(() => {
      const tab = this.tab();
      this.kind();
      untracked(() => {
        if (tab === 'waiting') this.waiting.reload();
        if (tab === 'orders') this.orders.load();
        if (tab === 'deductions') this.deductions.load();
      });
    });
    effect(() => {
      this.kind();
      untracked(() => this.chosen.set([]));
    });
  }

  ngOnInit(): void {
    for (const r of [this.waiting, this.orders, this.deductions]) r.limit.set(20);
    const params = this.route.snapshot.queryParamMap;
    const tab = params.get('tab');
    if (tab && this.tabs.some((t) => t.id === tab)) this.tab.set(tab);
    const status = params.get('status');
    if (status) this.orders.filters.set({ status });
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  isChosen(x: FinPayable): boolean {
    return this.chosen().some((c) => c.refId === x.refId);
  }

  /** One order is paid from one fund's account: choosing from another fund starts afresh. */
  choose(x: FinPayable, on: boolean): void {
    this.outcome.set(null);
    this.chosen.update((list) => {
      if (!on) return list.filter((c) => c.refId !== x.refId);
      const same = list.filter((c) => c.fundId === x.fundId);
      if (same.length !== list.length) this.outcome.set({ tone: 'warn', text: `One order pays from one fund. The choice now holds ${x.fundCode} fund items only.` });
      return [...same, x];
    });
  }

  ordered(): void {
    this.chosen.set([]);
    this.waiting.load();
  }

  export(): void {
    this.fin.download('/deductions/export', { category: this.deductions.filters().category }).subscribe({
      next: (b) => saveBlob(b, 'deductions.csv'),
      error: (e) => this.outcome.set({ tone: 'error', text: errorText(e) }),
    });
  }

  openVoucher(id: string): void {
    this.orders.closePanel();
    this.voucherId.set(id);
    this.voucherOpen.set(true);
  }
}
