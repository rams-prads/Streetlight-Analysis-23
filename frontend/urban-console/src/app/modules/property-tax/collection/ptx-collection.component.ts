import { Component, DestroyRef, Input, OnInit, computed, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { DayClose, Mismatch, PtxAccess, Receipt } from '../../../core/models/ptx.model';
import { PtxService } from '../../../core/services/ptx.service';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { DialogService } from '../../../core/services/dialog.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe, PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import { dateText, moneyExact } from '../../../shared/format/pj-format';
import {
  ConfirmationComponent, EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PJ_PAGE_SIZES, PaginationComponent,
  PjFilterChip, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxDocumentComponent } from '../shared/ptx-document.component';
import { PtxOutcome, PtxOutcomeComponent } from '../shared/ptx-register';
import { PaymentFormComponent } from './dialogs/payment-form/payment-form.component';
import { ReceiptPanelComponent, paidHow, receiptTag } from './dialogs/receipt-panel/receipt-panel.component';
import { DayCloseDialogComponent } from './dialogs/day-close-dialog/day-close-dialog.component';
import { PtxRemittanceComponent } from './remittance/ptx-remittance.component';
import { dmy, errorText, todayIso } from '../ptx-utils';

type Tab = 'pay' | 'receipts' | 'dayclose' | 'reconcile' | 'banking';
type ReceiptFilters = { from: string; to: string; mode: string };

/**
 * Counter and field collection (PT-31), receipts and reversals (PT-34, PT-35), day-end closing (PT-38) and reconciliation
 * (PT-35). Take a payment: find the property, take the payment, then a confirmation with the receipt to print. The receipts and
 * day-end closings are registers (PUROJAS spec 7.2): search, filters as chips, paging, and a record panel for a receipt.
 */
@Component({
  selector: 'app-ptx-collection',
  standalone: true,
  imports: [
    CommonModule, FormsModule, IconComponent, PjMoneyPipe, PjDatePipe, FieldComponent, FilterBarComponent, TagComponent, SkeletonRowsComponent,
    EmptyStateComponent, ErrorStateComponent, PaginationComponent, ConfirmationComponent, PtxDocumentComponent, PaymentFormComponent,
    ReceiptPanelComponent, DayCloseDialogComponent, PtxRemittanceComponent, PtxOutcomeComponent,
  ],
  templateUrl: './ptx-collection.component.html',
})
export class PtxCollectionComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private ptx = inject(PtxService);
  private dialog = inject(DialogService);
  private route = inject(ActivatedRoute);
  private destroyRef = inject(DestroyRef);
  i18n = inject(PtxI18nService);
  dmy = dmy;
  paidHow = paidHow;
  receiptTag = receiptTag;
  readonly today = todayIso();

  /** The part to show, chosen in the sidebar. */
  @Input() view = '';
  tab = signal<Tab>('pay');
  readonly notice = signal<PtxOutcome | null>(null);

  // ----- Take a payment -----
  upin = '';
  readonly payUpin = signal<string | null>(null);
  readonly lastReceipt = signal<Receipt | null>(null);
  readonly findError = signal('');

  // ----- Receipts register -----
  readonly modes = [
    { value: 'CASH', label: 'Cash' },
    { value: 'CHEQUE', label: 'Cheque' },
    { value: 'DD', label: 'Demand draft' },
    { value: 'UPI', label: 'UPI' },
    { value: 'POS', label: 'Card' },
    { value: 'ONLINE', label: 'Online' },
  ];
  readonly rSearch = signal('');
  readonly rf = signal<ReceiptFilters>({ from: todayIso(), to: todayIso(), mode: '' });
  readonly rFiltersOpen = signal(false);
  readonly receipts = signal<Receipt[]>([]);
  readonly rTotal = signal(0);
  readonly rSkip = signal(0);
  readonly rLimit = signal<number>(PJ_PAGE_SIZES[1]);
  readonly rLoading = signal(false);
  readonly rFailed = signal(false);
  readonly rLoadedAt = signal<Date | null>(null);
  readonly rPanel = signal<Receipt | null>(null);
  readonly rPanelOpen = signal(false);
  readonly shown = signal<Receipt | null>(null);
  private rRequest = 0;

  /** The receipt filters that are on, as removable chips; the dates show as one chip. */
  readonly receiptChips = computed<PjFilterChip[]>(() => {
    const f = this.rf();
    const list: PjFilterChip[] = [];
    if (f.from || f.to) {
      const label = f.from && f.from === f.to ? (f.from === this.today ? 'Today' : dateText(f.from))
        : f.from && f.to ? `${dateText(f.from)} to ${dateText(f.to)}` : f.from ? `From ${dateText(f.from)}` : `Up to ${dateText(f.to)}`;
      list.push({ id: 'dates', label });
    }
    if (f.mode) list.push({ id: 'mode', label: this.modes.find((m) => m.value === f.mode)?.label || f.mode });
    return list;
  });

  // ----- Day-end closings register -----
  readonly cSearch = signal('');
  readonly cStatus = signal('');
  readonly cFiltersOpen = signal(false);
  readonly closes = signal<DayClose[]>([]);
  readonly cTotal = signal(0);
  readonly cSkip = signal(0);
  readonly cLimit = signal<number>(PJ_PAGE_SIZES[1]);
  readonly cLoading = signal(false);
  readonly cFailed = signal(false);
  readonly cLoadedAt = signal<Date | null>(null);
  readonly closeDialog = signal(false);
  private cRequest = 0;

  readonly closeChips = computed<PjFilterChip[]>(() => {
    const s = this.cStatus();
    return s ? [{ id: 'status', label: s === 'SUBMITTED' ? 'Waiting to be counted' : 'Counted' }] : [];
  });

  // ----- Reconciliation (re-skinned only) -----
  reconDate = todayIso();
  mismatches = signal<Mismatch[] | null>(null);
  reconResult = signal<any | null>(null);
  reconHistory = signal<any[]>([]);
  busy = signal(false);

  ngOnInit(): void {
    if (!this.can('payment.collect')) this.tab.set(this.can('dayclose.verify') ? 'dayclose' : 'reconcile');
    if ((['pay', 'receipts', 'dayclose', 'reconcile', 'banking'] as Tab[]).includes(this.view as Tab)) this.tab.set(this.view as Tab);
    // ?upin= (from a property's panel or record) goes straight to the payment for that property
    this.route.queryParamMap.pipe(takeUntilDestroyed(this.destroyRef)).subscribe((q) => {
      const upin = q.get('upin');
      if (upin && this.can('payment.collect') && this.tab() === 'pay') {
        this.upin = upin;
        this.lastReceipt.set(null);
        this.findError.set('');
        this.payUpin.set(upin);
      }
    });
    this.setTab(this.tab());
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  setTab(t: Tab): void {
    this.tab.set(t);
    this.notice.set(null);
    if (t === 'receipts') this.loadReceipts();
    if (t === 'dayclose') this.loadCloses();
    if (t === 'reconcile' && this.can('payment.reconcile')) this.loadRecon();
  }

  // ===== Take a payment =====

  startPayment(): void {
    const u = this.upin.trim().toUpperCase();
    if (!u) {
      this.findError.set('Enter the property number from the bill');
      return;
    }
    this.findError.set('');
    this.payUpin.set(u);
  }

  /** The property could not be opened: back to the number, with what went wrong next to it. */
  lookupFailed(why: string): void {
    this.payUpin.set(null);
    this.findError.set(why);
  }

  onPaid(r: Receipt): void {
    this.payUpin.set(null);
    this.lastReceipt.set(r);
  }

  newPayment(): void {
    this.lastReceipt.set(null);
    this.upin = '';
    this.findError.set('');
  }

  // ===== Receipts =====

  setReceiptFilter(key: keyof ReceiptFilters | 'all', value: string): void {
    if (key === 'all') this.rf.set({ from: '', to: '', mode: '' });
    else this.rf.update((f) => ({ ...f, [key]: value }));
    this.reloadReceipts();
  }

  removeReceiptFilter(id: string): void {
    if (id === 'dates') this.rf.update((f) => ({ ...f, from: '', to: '' }));
    else this.rf.update((f) => ({ ...f, mode: '' }));
    this.reloadReceipts();
  }

  reloadReceipts(): void {
    this.rSkip.set(0);
    this.loadReceipts();
  }

  loadReceipts(): void {
    const id = ++this.rRequest;
    this.rLoading.set(true);
    this.rFailed.set(false);
    const f = this.rf();
    this.ptx.get('/receipts', { search: this.rSearch(), from: f.from, to: f.to, mode: f.mode, skip: this.rSkip(), limit: this.rLimit() }).subscribe({
      next: (r) => {
        if (id !== this.rRequest) return;
        this.receipts.set(r.items);
        this.rTotal.set(r.total);
        this.rLoading.set(false);
        this.rLoadedAt.set(new Date());
      },
      error: () => {
        if (id !== this.rRequest) return;
        this.receipts.set([]);
        this.rTotal.set(0);
        this.rLoading.set(false);
        this.rFailed.set(true);
      },
    });
  }

  openReceipt(r: Receipt): void {
    this.rPanel.set(r);
    this.rPanelOpen.set(true);
  }

  showReceipt(no: string): void {
    this.ptx.get<Receipt>(`/receipts/${encodeURIComponent(no)}`).subscribe({
      next: (r) => this.shown.set(r),
      error: (e) => this.notice.set({ tone: 'error', text: `The receipt could not be opened: ${errorText(e)}` }),
    });
  }

  // the record panel sits in the top layer, so it closes before the question opens, or the question would be hidden behind it
  async cancelReceipt(r: Receipt): Promise<void> {
    this.rPanelOpen.set(false);
    const reason = await this.dialog.prompt({ title: `Cancel receipt ${r.receiptNo}?`,
      message: 'A receipt is never changed. Cancelling it needs approval; once approved, the amount is owed on the property again.',
      inputLabel: 'Why it is being cancelled', required: true });
    if (!reason) return;
    this.ptx.post(`/receipts/${encodeURIComponent(r.receiptNo)}/cancel`, { reason }).subscribe({
      next: () => this.notice.set({ tone: 'ok', text: `Cancelling receipt ${r.receiptNo} has been sent for approval. It stays valid until it is approved.` }),
      error: (e) => this.notice.set({ tone: 'error', text: `Receipt ${r.receiptNo} was not cancelled: ${errorText(e)}` }),
    });
  }

  async chequeReturn(r: Receipt): Promise<void> {
    this.rPanelOpen.set(false);
    const what = r.paymentMode === 'DD' ? 'demand draft' : 'cheque';
    const reason = await this.dialog.prompt({ title: `The ${what} on receipt ${r.receiptNo} came back`,
      message: `The payment of ${moneyExact(r.amount)} is reversed, the return charge is added to the property and the payer is told by SMS.`,
      inputLabel: "The bank's reason", placeholder: 'For example, not enough money in the account', required: true });
    if (!reason) return;
    this.ptx.post(`/receipts/${encodeURIComponent(r.receiptNo)}/cheque-return`, { reason }).subscribe({
      next: () => {
        this.notice.set({ tone: 'warn', text: `Returned ${what} recorded on receipt ${r.receiptNo}. ${moneyExact(r.amount)} and the return charge are owed on ${r.upin} again.` });
        this.loadReceipts();
      },
      error: (e) => this.notice.set({ tone: 'error', text: `The returned ${what} was not recorded: ${errorText(e)}` }),
    });
  }

  // ===== Day-end closings =====

  setCloseStatus(s: string): void {
    this.cStatus.set(s);
    this.reloadCloses();
  }

  reloadCloses(): void {
    this.cSkip.set(0);
    this.loadCloses();
  }

  loadCloses(): void {
    const id = ++this.cRequest;
    this.cLoading.set(true);
    this.cFailed.set(false);
    this.ptx.get('/day-close', { search: this.cSearch(), status: this.cStatus(), skip: this.cSkip(), limit: this.cLimit() }).subscribe({
      next: (r) => {
        if (id !== this.cRequest) return;
        this.closes.set(r.items);
        this.cTotal.set(r.total);
        this.cLoading.set(false);
        this.cLoadedAt.set(new Date());
      },
      error: () => {
        if (id !== this.cRequest) return;
        this.closes.set([]);
        this.cTotal.set(0);
        this.cLoading.set(false);
        this.cFailed.set(true);
      },
    });
  }

  /** "₹200.00 short" or "₹50.00 over": counted cash against what the receipts say. */
  difference(variance: number): string {
    return `${moneyExact(Math.abs(variance))} ${variance < 0 ? 'short' : 'over'}`;
  }

  async verify(c: DayClose): Promise<void> {
    const got = await this.dialog.prompt({ title: `Count the cash from ${c.collector}`,
      message: `The receipts for ${dateText(c.closeDate)} come to ${moneyExact(c.systemCash)} in cash; ${c.collector} declared ${moneyExact(c.declaredCash)}.`,
      inputLabel: 'Cash actually handed over (₹)', initialValue: String(c.declaredCash), required: true });
    if (got === null) return;
    const received = Number(got);
    if (!Number.isFinite(received) || received < 0) {
      this.notice.set({ tone: 'error', text: `"${got}" is not an amount. Nothing was saved; count the cash again.` });
      return;
    }
    this.ptx.post(`/day-close/${c.id}/verify`, { receivedCash: received }).subscribe({
      next: (r) => {
        this.notice.set(r.variance
          ? { tone: 'warn', text: `${c.collector}'s day is counted: ${this.difference(r.variance)} against the receipts. The difference is on record.` }
          : { tone: 'ok', text: `${c.collector}'s day is counted: the cash matches the receipts.` });
        this.loadCloses();
      },
      error: (e) => this.notice.set({ tone: 'error', text: `The count was not saved: ${errorText(e)}` }),
    });
  }

  onClosed(done: boolean): void {
    this.closeDialog.set(false);
    if (done) this.reloadCloses();
  }

  // ===== Reconciliation =====

  loadRecon(): void {
    this.ptx.get('/reconciliation', { limit: 10 }).subscribe({
      next: (r) => this.reconHistory.set(r.items),
      error: () => this.reconHistory.set([]),
    });
  }

  /** Uses the gateway stand-in's statement for the day; with the real gateway the bank file is loaded here (PT-35). */
  reconcile(): void {
    this.busy.set(true);
    this.ptx.get<{ reference: string; amount: number }[]>('/reconciliation/stand-in-statement', { date: this.reconDate }).subscribe({
      next: (rows) =>
        this.ptx.post('/reconciliation', { statementDate: this.reconDate, source: 'GATEWAY', rows }).subscribe({
          next: (r) => {
            this.busy.set(false);
            this.reconResult.set(r);
            this.mismatches.set(r.mismatches);
            this.loadRecon();
          },
          error: (e) => {
            this.busy.set(false);
            this.dialog.showToast(errorText(e), 'error');
          },
        }),
      error: (e) => {
        this.busy.set(false);
        this.dialog.showToast(errorText(e), 'error');
      },
    });
  }

  statusCheck(): void {
    this.ptx.post('/payments/online/status-check').subscribe({
      next: (r) => this.dialog.showToast(`${r.checked} waiting online payment(s) checked: ${r.completed.length} completed, ${r.failed.length} failed.`, 'info'),
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }
}
