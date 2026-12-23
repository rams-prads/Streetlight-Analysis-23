import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { DemandNotice, DemandRow, Page, PtxAccess, RateTable } from '../../../core/models/ptx.model';
import { PtxService } from '../../../core/services/ptx.service';
import { PtxI18nService } from '../../../core/services/ptx-i18n.service';
import { DialogService } from '../../../core/services/dialog.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PtxPagerComponent } from '../shared/ptx-pager.component';
import { PjDatePipe, PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import { moneyExact, plural } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister, wardText } from '../shared/ptx-register';
import { BillPanelComponent, deliveryTag } from './dialogs/bill-panel/bill-panel.component';
import { PtxDocumentComponent } from '../shared/ptx-document.component';
import { RateTableDialogComponent } from './dialogs/rate-table-dialog/rate-table-dialog.component';
import { BillingRunDialogComponent } from './dialogs/billing-run-dialog/billing-run-dialog.component';
import { RevisionPreviewDialogComponent } from './dialogs/revision-preview-dialog/revision-preview-dialog.component';
import { LOCATION_METHODS, methodOf } from './rate-methods';
import { BillBatchDialogComponent } from './dialogs/bill-batch-dialog/bill-batch-dialog.component';
import { Pager, dmy, errorText, periodName, periodsBack } from '../ptx-utils';

type Tab = 'bills' | 'rates' | 'jobs';

/** Rate tables with versions (PT-10), raising bills by period (PT-30), general revision (PT-15) and the bills list. */
@Component({
  selector: 'app-ptx-billing',
  standalone: true,
  imports: [
    CommonModule, FormsModule, IconComponent, PtxPagerComponent, PtxDocumentComponent, RateTableDialogComponent, BillingRunDialogComponent,
    BillBatchDialogComponent, RevisionPreviewDialogComponent, PjMoneyPipe, PjDatePipe, FilterBarComponent, FieldComponent, TagComponent, SkeletonRowsComponent,
    EmptyStateComponent, ErrorStateComponent, PaginationComponent, PtxOutcomeComponent, BillPanelComponent,
  ],
  templateUrl: './ptx-billing.component.html',
})
export class PtxBillingComponent implements OnInit {
  @Input({ required: true }) access!: PtxAccess;
  private ptx = inject(PtxService);
  private dialog = inject(DialogService);
  i18n = inject(PtxI18nService);
  dmy = dmy;
  periodName = periodName;

  /** The part to show, chosen in the sidebar. */
  @Input() view = '';
  tab = signal<Tab>('bills');
  periods: string[] = [];
  deliveryTag = deliveryTag;
  readonly deliveries = [
    { value: 'PENDING', label: 'Not yet handed out' },
    { value: 'DELIVERED', label: 'Delivered' },
    { value: 'NOT_DELIVERED', label: 'Could not deliver' },
  ];
  /** The bills register; its summary of deliveries is loaded with it when a period is chosen. */
  readonly bills = new PtxRegister(
    (q) => {
      this.loadSummary();
      return this.ptx.get<Page<DemandRow>>('/demands', q);
    },
    { period: '', wardId: '', delivery: '' },
    {
      period: (v) => periodName(v),
      wardId: (v) => wardText(this.access.wards, v, this.i18n.t('ward')),
      delivery: (v) => this.deliveries.find((o) => o.value === v)?.label || v,
    },
  );
  summary = signal<{ PENDING: number; DELIVERED: number; NOT_DELIVERED: number; total: number } | null>(null);
  readonly outcome = signal<PtxOutcome | null>(null);
  batchOpen = signal(false);
  doc = signal<DemandNotice | null>(null);
  tables = signal<RateTable[]>([]);
  viewTable = signal<RateTable | null>(null);
  /** The version whose effect on every ward is being shown. */
  readonly previewOf = signal<RateTable | null>(null);
  readonly methodOf = methodOf;
  jobs = signal<any[]>([]);
  jobPager = new Pager(10);
  rateDialog = signal(false);
  runDialog = signal<'DEMAND' | 'REVISION' | null>(null);

  ngOnInit(): void {
    this.periods = periodsBack(this.access.currentPeriod, 6);
    this.bills.filters.update((f) => ({ ...f, period: this.access.currentPeriod }));
    this.setTab((['bills', 'rates', 'jobs'] as Tab[]).includes(this.view as Tab) ? (this.view as Tab) : 'bills');
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  setTab(t: Tab): void {
    this.tab.set(t);
    if (t === 'bills') this.bills.load();
    if (t === 'rates') this.loadTables();
    if (t === 'jobs') this.loadJobs();
  }

  loadSummary(): void {
    const f = this.bills.filters();
    if (!f.period) {
      this.summary.set(null);
      return;
    }
    this.ptx.get('/demands/delivery-summary', { period: f.period, wardId: f.wardId }).subscribe({
      next: (s) => this.summary.set(s),
      error: () => this.summary.set(null),
    });
  }

  /** One sentence on how the period's bills are being handed out. */
  deliveryLine(s: { PENDING: number; DELIVERED: number; NOT_DELIVERED: number; total: number }): string {
    const parts = [`${plural(s.DELIVERED, 'delivered', 'delivered')}`, `${plural(s.PENDING, 'still to hand out', 'still to hand out')}`];
    if (s.NOT_DELIVERED) parts.push(plural(s.NOT_DELIVERED, 'could not be delivered', 'could not be delivered'));
    return `${periodName(this.bills.filters().period)}: ${plural(s.total, 'bill')}, ${parts.join(', ')}.`;
  }

  showBill(no: string): void {
    this.ptx.get<DemandNotice>(`/demands/${encodeURIComponent(no)}`).subscribe({
      next: (d) => this.doc.set(d),
      error: (e) => this.outcome.set({ tone: 'error', text: `The bill could not be opened: ${errorText(e)}` }),
    });
  }

  /** A bill is never edited: the correction is its own entry, approved by the Commissioner or the Revenue Officer. */
  async correct(b: DemandRow): Promise<void> {
    this.bills.closePanel();
    const amount = await this.dialog.prompt({ title: `Correct bill ${b.demandNo}`,
      message: `The bill is ${moneyExact(b.amount)}. A plus amount raises it and a minus amount lowers it. The bill itself is not changed: the correction is a separate entry that needs approval.`,
      inputLabel: 'Amount in ₹ (minus lowers the bill)', placeholder: 'For example, -120.50', required: true });
    if (amount === null) return;
    const value = Number(amount);
    if (!Number.isFinite(value) || value === 0) {
      this.outcome.set({ tone: 'error', text: `"${amount}" is not an amount. Nothing was sent; correct the bill again.` });
      return;
    }
    const reason = await this.dialog.prompt({ title: 'Why is the bill being corrected?', inputLabel: 'Reason', required: true });
    if (!reason) return;
    this.ptx.post(`/demands/${encodeURIComponent(b.demandNo)}/corrections`, { amount: value, reason }).subscribe({
      next: (r) => this.outcome.set({ tone: 'ok',
        text: `The correction to bill ${b.demandNo} has been sent for approval. Once approved, the bill goes from ${moneyExact(r.billNow)} to ${moneyExact(r.billAfter)}.` }),
      error: (e) => this.outcome.set({ tone: 'error', text: `The correction to bill ${b.demandNo} was not sent: ${errorText(e)}` }),
    });
  }

  loadTables(): void {
    this.ptx.get<RateTable[]>('/rate-tables').subscribe({
      next: (t) => this.tables.set(t),
      error: (e) => {
        this.tables.set([]);
        this.dialog.showToast(errorText(e), 'error');
      },
    });
  }

  loadJobs(): void {
    this.ptx.get('/jobs', this.jobPager.query()).subscribe({
      next: (r) => {
        this.jobs.set(r.items);
        this.jobPager.total.set(r.total);
      },
      error: (e) => {
        this.jobs.set([]);
        this.dialog.showToast(errorText(e), 'error');
      },
    });
  }

  inForce(): RateTable | undefined {
    return this.tables().find((t) => t.inForce);
  }

  taxRates(t: RateTable): { k: string; v: number }[] {
    const r = t.rules?.[methodOf(t.rules).rates] || {};
    return Object.keys(r).map((k) => ({ k, v: r[k] }));
  }

  zoneNames(t: RateTable): string[] {
    return Object.keys(t.rules?.[methodOf(t.rules).values] || {});
  }

  /** How the place of a property counts in this version, in a sentence. */
  locationText(t: RateTable): string {
    const how = t.rules?.locationMethod || 'ROAD_CLASS';
    const corner = Number(t.rules?.cornerPlotFactorPercent ?? 100);
    return `Location counts ${LOCATION_METHODS.find((m) => m.value === how)!.label.toLowerCase()}${how !== 'NONE' && corner !== 100 ? `, and a corner plot counts ${corner}%` : ''}.`;
  }

  limitText(t: RateTable): string {
    const l = t.rules?.revisionLimits || {};
    const parts = [l.maxIncreasePercent != null && `rise by at most ${l.maxIncreasePercent}%`, l.maxDecreasePercent != null && `fall by at most ${l.maxDecreasePercent}%`].filter(Boolean);
    return parts.length ? `In one revision a tax may ${parts.join(' and ')}.` : '';
  }

  usageName(code: string): string {
    return this.i18n.name(this.access.codes.USAGE?.find((c) => c.code === code), code);
  }

  onRateClosed(proposed: boolean): void {
    this.rateDialog.set(false);
    if (proposed) this.loadTables();
  }

  onRunClosed(ran: boolean): void {
    this.runDialog.set(null);
    if (ran) {
      if (this.tab() === 'bills') this.bills.load();
      if (this.tab() === 'jobs') this.loadJobs();
    }
  }
}
