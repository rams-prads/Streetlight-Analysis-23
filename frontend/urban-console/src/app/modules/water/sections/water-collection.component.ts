import { ChangeDetectorRef, Component, DestroyRef, Input, OnInit, computed, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { EMPTY, Observable, expand, reduce } from 'rxjs';
import { Page } from '../../../core/models/ptx.model';
import { WaterAccess, WaterDayClose, WaterReceipt } from '../../../core/models/water.model';
import { WaterService } from '../../../core/services/water.service';
import { WaterI18nService } from '../../../core/services/water-i18n.service';
import { DialogService } from '../../../core/services/dialog.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe, PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import { dateText, moneyExact } from '../../../shared/format/pj-format';
import {
  ConfirmationComponent, EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent,
  PjFilterChip, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { WaterDocumentComponent } from '../water-document.component';
import { WaterPaymentFormComponent } from '../dialogs/payment-form/water-payment-form.component';
import { WaterReceiptPanelComponent, waterPaidHow, waterReceiptTag } from '../dialogs/receipt-panel/water-receipt-panel.component';
import { WaterDayCloseDialogComponent } from '../dialogs/day-close-dialog/water-day-close-dialog.component';
import { downloadCsv, dmy, errorText, todayIso } from '../water-utils';

type View = 'counter' | 'receipts' | 'online' | 'dayclose' | 'reconcile';

/**
 * Counter and field collection (WB-30..WB-32), receipts with cancellations and returned cheques (WB-33, WB-36), day-end closing
 * (WB-37), online payment and reconciliation (WB-34, WB-35), as in Property Tax. Take a payment: find the connection, take the
 * payment, then a confirmation with the receipt to print. Receipts and day-end closings are registers (PUROJAS spec 7.2).
 * What happened to money stays on the page until dismissed, never in a toast.
 */
@Component({
  selector: 'app-water-collection',
  standalone: true,
  imports: [
    CommonModule, FormsModule, IconComponent, PjMoneyPipe, PjDatePipe, FieldComponent, FilterBarComponent, TagComponent, SkeletonRowsComponent,
    EmptyStateComponent, ErrorStateComponent, PaginationComponent, ConfirmationComponent, PtxOutcomeComponent, WaterDocumentComponent,
    WaterPaymentFormComponent, WaterReceiptPanelComponent, WaterDayCloseDialogComponent,
  ],
  templateUrl: './water-collection.component.html',
})
export class WaterCollectionComponent implements OnInit {
  @Input() access!: WaterAccess;
  /** The part of the screen chosen in the sidebar (the :view of the route). */
  @Input() part = '';
  private water = inject(WaterService);
  private dialog = inject(DialogService);
  private cdr = inject(ChangeDetectorRef);
  private route = inject(ActivatedRoute);
  private destroyRef = inject(DestroyRef);
  i18n = inject(WaterI18nService);
  dmy = dmy;
  paidHow = waterPaidHow;
  receiptTag = waterReceiptTag;
  readonly today = todayIso();

  readonly view = signal<View>('counter');
  readonly notice = signal<PtxOutcome | null>(null);

  // ----- Take a payment -----
  consumerNo = '';
  readonly payFor = signal<string | null>(null);
  readonly lastReceipt = signal<WaterReceipt | null>(null);
  readonly findError = signal('');

  // ----- Receipts register -----
  readonly modes = [
    { value: 'CASH', label: 'Cash' },
    { value: 'CHEQUE', label: 'Cheque' },
    { value: 'DD', label: 'Demand draft' },
    { value: 'UPI', label: 'UPI' },
    { value: 'ONLINE', label: 'Online' },
    { value: 'BBPS', label: 'Bharat BillPay' },
  ];
  readonly receipts = new PtxRegister<WaterReceipt>(
    (q) => this.water.get<Page<WaterReceipt>>('/receipts', q),
    { from: todayIso(), to: todayIso(), mode: '' },
    {
      from: (v) => (v === this.today ? 'From today' : `From ${dateText(v)}`),
      to: (v) => (v === this.today ? 'Up to today' : `Up to ${dateText(v)}`),
      mode: (v) => this.modes.find((m) => m.value === v)?.label || v,
    },
  );
  readonly shown = signal<WaterReceipt | null>(null);
  readonly exporting = signal(false);

  /** The receipt filters as chips, with the two dates said as one: "Today", "1 Dec 2026 to 3 Dec 2026". */
  readonly receiptChips = computed<PjFilterChip[]>(() => {
    const f = this.receipts.filters();
    const day = (v: string) => (v === this.today ? 'today' : dateText(v));
    const list: PjFilterChip[] = [];
    if (f['from'] || f['to']) {
      const label = f['from'] && f['from'] === f['to'] ? (f['from'] === this.today ? 'Today' : dateText(f['from']))
        : f['from'] && f['to'] ? `${dateText(f['from'])} to ${day(f['to'])}` : f['from'] ? `From ${day(f['from'])}` : `Up to ${day(f['to'])}`;
      list.push({ id: 'dates', label });
    }
    if (f['mode']) list.push({ id: 'mode', label: this.modes.find((m) => m.value === f['mode'])?.label || f['mode'] });
    return list;
  });

  removeReceiptChip(id: string): void {
    if (id !== 'dates') return this.receipts.remove(id);
    this.receipts.filters.update((f) => ({ ...f, from: '', to: '' }));
    this.receipts.reload();
  }

  // ----- Day-end closings register -----
  readonly closes = new PtxRegister<WaterDayClose>(
    (q) => this.water.get<Page<WaterDayClose>>('/day-close', q),
    { status: '' },
    { status: (v) => (v === 'SUBMITTED' ? 'Waiting to be counted' : 'Counted') },
  );
  readonly closeDialog = signal(false);

  // ----- Online payment (restyled only) -----
  online = { consumerNo: '', amount: 0 };
  readonly order = signal<any>(null);

  // ----- Reconciliation (restyled only) -----
  recDate = todayIso();
  recRows: { reference: string; amount: number }[] = [];
  readonly recResult = signal<any>(null);
  readonly recHistory = signal<any[]>([]);

  ngOnInit(): void {
    const ok: Record<View, boolean> = {
      counter: this.can('payment.collect'), receipts: true, online: true,
      dayclose: this.can('dayclose.submit') || this.can('dayclose.verify'), reconcile: this.can('payment.reconcile'),
    };
    let start: View = ok.counter ? 'counter' : 'receipts';
    if (ok[this.part as View]) start = this.part as View;
    this.setView(start);
    // "Take payment" from a connection's panel arrives with its consumer number: go straight to the payment
    this.route.queryParamMap.pipe(takeUntilDestroyed(this.destroyRef)).subscribe((q) => {
      const no = q.get('consumerNo');
      if (no && this.view() === 'counter' && this.can('payment.collect')) {
        this.consumerNo = no;
        this.lastReceipt.set(null);
        this.findError.set('');
        this.payFor.set(no.trim().toUpperCase());
      }
    });
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  setView(v: View): void {
    this.view.set(v);
    this.notice.set(null);
    this.shown.set(null);
    if (v === 'receipts') this.receipts.load();
    if (v === 'dayclose') this.closes.load();
    if (v === 'reconcile') this.loadRecHistory();
  }

  // ===== Take a payment =====

  startPayment(): void {
    const no = this.consumerNo.trim().toUpperCase();
    if (!no) {
      this.findError.set('Enter the consumer number from the bill');
      return;
    }
    this.findError.set('');
    // the old number from before the new system works too: find the connection that carries it
    this.water.searchConnections({ search: no, limit: 5 }).subscribe({
      next: (page) => {
        const hit = page.items.find((c) => c.consumerNo.toUpperCase() === no || (c.oldConsumerNo || '').toUpperCase() === no);
        this.payFor.set(hit ? hit.consumerNo : no);
      },
      error: () => this.payFor.set(no),
    });
  }

  /** The connection could not be opened: back to the number, with what went wrong next to it. */
  lookupFailed(why: string): void {
    this.payFor.set(null);
    this.findError.set(why);
  }

  onPaid(r: WaterReceipt): void {
    this.payFor.set(null);
    this.lastReceipt.set(r);
  }

  newPayment(): void {
    this.lastReceipt.set(null);
    this.consumerNo = '';
    this.findError.set('');
  }

  // ===== Receipts =====

  showReceipt(no: string): void {
    this.receipts.closePanel();
    this.water.receipt(no).subscribe({
      next: (r) => this.shown.set(r),
      error: (e) => this.notice.set({ tone: 'error', text: `The receipt could not be opened: ${errorText(e)}` }),
    });
  }

  /** Every receipt that matches, not just this page, as a spreadsheet file. */
  exportReceipts(): void {
    const query = { search: this.receipts.search().trim(), ...this.receipts.filters(), limit: 100 };
    const page = (skip: number): Observable<Page<WaterReceipt>> => this.water.get<Page<WaterReceipt>>('/receipts', { ...query, skip });
    this.exporting.set(true);
    page(0)
      .pipe(
        expand((p) => (p.skip + p.items.length < p.total && p.items.length ? page(p.skip + p.items.length) : EMPTY)),
        reduce((all, p) => all.concat(p.items), [] as WaterReceipt[]),
      )
      .subscribe({
        next: (rows) => {
          this.exporting.set(false);
          const f = this.receipts.filters();
          downloadCsv(`water-receipts-${f['from'] || 'start'}-${f['to'] || 'today'}`, rows, [
            { key: 'receiptNo', label: 'Receipt no' }, { key: 'receiptDate', label: 'Date' }, { key: 'consumerNo', label: 'Consumer no' },
            { key: 'applicationNo', label: 'Application no' }, { key: 'amount', label: 'Amount' }, { key: 'paymentMode', label: 'Mode' },
            { key: 'channel', label: 'Channel' }, { key: 'status', label: 'Status' }, { key: 'collectedBy', label: 'Collected by' },
          ]);
        },
        error: (e) => {
          this.exporting.set(false);
          this.notice.set({ tone: 'error', text: `The receipts could not be downloaded: ${errorText(e)}` });
        },
      });
  }

  // the record panel sits in the top layer, so it closes before the question opens, or the question would be hidden behind it
  async cancelReceipt(r: WaterReceipt): Promise<void> {
    this.receipts.closePanel();
    const reason = await this.dialog.prompt({ title: `Cancel receipt ${r.receiptNo}?`,
      message: 'A receipt is never changed. Cancelling it needs approval; once approved, the amount is owed on the connection again.',
      inputLabel: 'Why it is being cancelled', required: true });
    if (!reason) return;
    this.water.post(`/receipts/${encodeURIComponent(r.receiptNo)}/cancel`, { reason }).subscribe({
      next: () => this.notice.set({ tone: 'ok', text: `Cancelling receipt ${r.receiptNo} has been sent for approval. It stays valid until it is approved.` }),
      error: (e) => this.notice.set({ tone: 'error', text: `Receipt ${r.receiptNo} was not cancelled: ${errorText(e)}` }),
    });
  }

  async chequeReturn(r: WaterReceipt): Promise<void> {
    this.receipts.closePanel();
    const what = r.paymentMode === 'DD' ? 'demand draft' : 'cheque';
    const reason = await this.dialog.prompt({ title: `The ${what} on receipt ${r.receiptNo} came back`,
      message: `The payment of ${moneyExact(r.amount)} is reversed, the return charge is added to the connection and the payer is told by SMS.`,
      inputLabel: "The bank's reason", placeholder: 'For example, not enough money in the account', required: true });
    if (!reason) return;
    this.water.post(`/receipts/${encodeURIComponent(r.receiptNo)}/cheque-return`, { reason }).subscribe({
      next: (x) => {
        const charge = x?.chargeAdded ? ` and the return charge of ${moneyExact(x.chargeAdded)}` : ' and the return charge';
        this.notice.set({ tone: 'warn', text: `Returned ${what} recorded on receipt ${r.receiptNo}. ${moneyExact(r.amount)}${charge} are owed on ${r.consumerNo || 'the connection'} again.` });
        this.receipts.load();
      },
      error: (e) => this.notice.set({ tone: 'error', text: `The returned ${what} was not recorded: ${errorText(e)}` }),
    });
  }

  // ===== Day-end closings =====

  /** "₹200.00 short" or "₹50.00 over": counted cash against what the receipts say. */
  difference(variance: number): string {
    return `${moneyExact(Math.abs(variance))} ${variance < 0 ? 'short' : 'over'}`;
  }

  async verify(c: WaterDayClose): Promise<void> {
    const got = await this.dialog.prompt({ title: `Count the cash from ${c.collector}`,
      message: `The receipts for ${dateText(c.closeDate)} come to ${moneyExact(c.systemCash)} in cash; ${c.collector} declared ${moneyExact(c.declaredCash)}.`,
      inputLabel: 'Cash actually handed over (₹)', initialValue: String(c.declaredCash), required: true });
    if (got === null) return;
    const received = Number(got);
    if (!Number.isFinite(received) || received < 0) {
      this.notice.set({ tone: 'error', text: `"${got}" is not an amount. Nothing was saved; count the cash again.` });
      return;
    }
    this.water.post<WaterDayClose>(`/day-close/${c.id}/verify`, { receivedCash: received }).subscribe({
      next: (r) => {
        this.notice.set(r.variance
          ? { tone: 'warn', text: `${c.collector}'s day is counted: ${this.difference(r.variance)} against the receipts. The difference is on record.` }
          : { tone: 'ok', text: `${c.collector}'s day is counted: the cash matches the receipts.` });
        this.closes.load();
      },
      error: (e) => this.notice.set({ tone: 'error', text: `The count was not saved: ${errorText(e)}` }),
    });
  }

  onClosed(done: boolean): void {
    this.closeDialog.set(false);
    if (done) this.closes.reload();
  }

  // ===== Online payment (stand-in gateway) =====

  startOnline(): void {
    this.water.post('/payments/online/initiate', { consumerNo: this.online.consumerNo.trim().toUpperCase(), amount: Number(this.online.amount) }).subscribe({
      next: (o) => this.order.set(o),
      error: (e) => this.notice.set({ tone: 'error', text: `The online payment could not be started: ${errorText(e)}` }),
    });
  }

  gateway(outcome: 'SUCCESS' | 'SUCCESS_NO_CALLBACK' | 'FAILURE'): void {
    const o = this.order();
    this.water.post('/payments/online/stub-gateway', { orderId: o.orderId, outcome }).subscribe({
      next: (r) => {
        this.order.set({ ...o, result: r });
        this.notice.set({ tone: r.status === 'FAILED' ? 'warn' : 'ok', text: r.receipt
          ? `Paid: receipt ${r.receipt.receiptNo} for ${moneyExact(r.receipt.amount)}.`
          : r.message || (r.status === 'FAILED' ? 'The payment failed. Nothing was taken.' : 'The bank took the money, but its confirmation has not arrived yet.') });
        if (r.receipt) this.showReceipt(r.receipt.receiptNo);
      },
      error: (e) => this.notice.set({ tone: 'error', text: errorText(e) }),
    });
  }

  statusCheck(): void {
    this.water.post('/payments/online/status-check', {}).subscribe({
      next: (r) => {
        this.notice.set({ tone: r.completed.length ? 'ok' : 'warn',
          text: `${r.checked} waiting online ${r.checked === 1 ? 'payment' : 'payments'} checked: ${r.completed.length} completed, ${r.failed.length} failed.` });
        if (r.completed.length) this.showReceipt(r.completed[0].receiptNo);
      },
      error: (e) => this.notice.set({ tone: 'error', text: errorText(e) }),
    });
  }

  // ===== Reconciliation =====

  loadStandIn(): void {
    this.water.get('/reconciliation/stand-in-statement', { date: this.recDate }).subscribe({
      next: (rows) => {
        this.recRows = rows.map((r: any) => ({ reference: r.reference, amount: r.amount }));
        this.notice.set({ tone: 'ok', text: `${rows.length} ${rows.length === 1 ? 'line' : 'lines'} loaded from the stand-in gateway's statement.` });
      },
      error: (e) => this.notice.set({ tone: 'error', text: errorText(e) }),
    });
  }

  loadStatementFile(ev: Event): void {
    const file = (ev.target as HTMLInputElement).files?.[0];
    if (!file) return;
    file.text().then((t) => {
      this.recRows = t.split(/\r?\n/).slice(1).map((l) => l.split(',')).filter((c) => c[0]?.trim())
        .map((c) => ({ reference: c[0].trim(), amount: Number(c[1]) }));
      this.cdr.markForCheck();
    });
  }

  reconcile(): void {
    this.water.post('/reconciliation', { statementDate: this.recDate, source: 'GATEWAY', rows: this.recRows }).subscribe({
      next: (r) => {
        this.recResult.set(r);
        this.loadRecHistory();
      },
      error: (e) => this.notice.set({ tone: 'error', text: `The statement was not matched: ${errorText(e)}` }),
    });
  }

  loadRecHistory(): void {
    this.water.get('/reconciliation').subscribe({ next: (r) => this.recHistory.set(r), error: () => this.recHistory.set([]) });
  }

  /** A mismatch type in words: "Not in system". */
  words(code: string): string {
    const t = (code || '').replaceAll('_', ' ').toLowerCase();
    return t.charAt(0).toUpperCase() + t.slice(1);
  }
}
