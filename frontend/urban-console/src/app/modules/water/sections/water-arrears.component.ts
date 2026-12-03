import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { EMPTY, Observable, expand, map, reduce, tap } from 'rxjs';
import { Page } from '../../../core/models/ptx.model';
import { WaterAccess, WaterOrder } from '../../../core/models/water.model';
import { WaterService } from '../../../core/services/water.service';
import { WaterI18nService } from '../../../core/services/water-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import {
  ConfirmDialogComponent, EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent,
  SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister, wardText } from '../../property-tax/shared/ptx-register';
import { WaterDefaulter, WaterDefaulterPanelComponent, ageTag } from '../dialogs/defaulter-panel/water-defaulter-panel.component';
import { WaterOrderProofDialogComponent } from '../dialogs/order-proof-dialog/water-order-proof-dialog.component';
import { WaterReconnectionDialogComponent } from '../dialogs/reconnection-dialog/water-reconnection-dialog.component';
import { WaterRefundDialogComponent } from '../dialogs/refund-dialog/water-refund-dialog.component';
import { WaterWaiverDialogComponent } from '../dialogs/waiver-dialog/water-waiver-dialog.component';
import { downloadCsv, errorText, todayIso } from '../water-utils';

interface Ageing {
  asOf: string;
  bands: string[];
  totals: Record<string, number>;
  byWard: any[];
  defaulterCount: number;
  defaulters: Page<WaterDefaulter>;
  note: string;
}

interface DailyJob { path: string; label: string; done: string }

/**
 * Arrears (WB-40..WB-46): the daily jobs, the dues by age, the defaulter list, and the notice, disconnection and
 * reconnection orders with their field proof. Lists follow the PUROJAS register layout (spec 7.2); waivers, refunds, proof
 * and reconnection are separate dialogs; outcomes show on the page, never in a toast.
 */
@Component({
  selector: 'app-water-arrears',
  standalone: true,
  imports: [
    IconComponent, PjMoneyPipe, FilterBarComponent, FieldComponent, TagComponent, SkeletonRowsComponent, EmptyStateComponent, ErrorStateComponent,
    PaginationComponent, ConfirmDialogComponent, PtxOutcomeComponent, WaterDefaulterPanelComponent, WaterWaiverDialogComponent,
    WaterRefundDialogComponent, WaterOrderProofDialogComponent, WaterReconnectionDialogComponent,
  ],
  templateUrl: './water-arrears.component.html',
})
export class WaterArrearsComponent implements OnInit {
  @Input() access!: WaterAccess;
  /** The part of the screen chosen in the sidebar (the :view of the route). */
  @Input() part = '';
  private water = inject(WaterService);
  i18n = inject(WaterI18nService);
  readonly dateText = dateText;
  readonly ageTag = ageTag;

  readonly view = signal<'ageing' | 'orders'>('ageing');
  readonly notice = signal<PtxOutcome | null>(null);

  readonly jobs: DailyJob[] = [
    { path: '/arrears/penalty-run', label: 'Add the late fee', done: 'Late fees are added' },
    { path: '/arrears/reminders-run', label: 'Send due-date reminders', done: 'Reminders are sent' },
    { path: '/arrears/disconnection-run', label: 'Issue disconnection notices', done: 'Notices are issued and the disconnection list is updated' },
    { path: '/jobs/daily', label: 'Run every daily job', done: 'Every daily job has run' },
  ];
  readonly askingJob = signal<DailyJob | null>(null);
  readonly jobRunning = signal(false);
  readonly jobResult = signal<{ label: string; lines: string[] } | null>(null);

  // dues by age and the defaulters
  readonly ageing = signal<Ageing | null>(null);
  readonly defaulters = new PtxRegister(
    (q) => this.water.get<Ageing>('/arrears/ageing', q).pipe(tap((a) => this.ageing.set(a)), map((a): Page<WaterDefaulter> => a.defaulters)),
    { wardId: '', minDue: '' },
    {
      wardId: (v) => wardText(this.access.wards, v, this.i18n.t('ward')),
      minDue: (v) => `Owing ₹${v} or more`,
    },
  );
  readonly exporting = signal(false);
  readonly waiverFor = signal<WaterDefaulter | null>(null);
  readonly refunding = signal(false);

  // orders
  readonly orderTypes = [
    { value: 'NOTICE', label: 'Disconnection notices' },
    { value: 'DISCONNECTION', label: 'To disconnect' },
    { value: 'RECONNECTION', label: 'To reconnect' },
  ];
  readonly orderStatuses = [
    { value: '', label: 'Any' },
    { value: 'OPEN', label: 'Notice running' },
    { value: 'LISTED', label: 'Listed' },
    { value: 'PENDING', label: 'To do' },
    { value: 'AWAITING_PAYMENT', label: 'Waiting for payment' },
    { value: 'EXECUTED', label: 'Done' },
    { value: 'COMPLETED', label: 'Closed' },
    { value: 'WITHDRAWN', label: 'Withdrawn' },
    { value: 'CANCELLED', label: 'Cancelled' },
  ];
  readonly orders = new PtxRegister(
    (q) => this.water.orders(q),
    { type: 'DISCONNECTION', status: 'PENDING' },
    {
      type: (v) => this.orderTypes.find((o) => o.value === v)?.label || v,
      status: (v) => this.orderStatuses.find((o) => o.value === v)?.label || v,
    },
  );
  readonly proofFor = signal<WaterOrder | null>(null);
  readonly reconnecting = signal(false);

  ngOnInit(): void {
    if (!this.can('arrears.manage') && !this.can('reports.view')) this.view.set('orders');
    else if (this.part === 'orders' || this.part === 'ageing') this.view.set(this.part);
    if (this.view() === 'ageing') this.defaulters.load();
    else this.orders.load();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  wardName(w: any): string {
    return w.wardName ? `${w.wardNumber} · ${w.wardName}` : `${w.wardNumber ?? '–'}`;
  }

  // ---- daily jobs ------------------------------------------------------------------------------------------------

  runJob(): void {
    const job = this.askingJob();
    this.askingJob.set(null);
    if (!job) return;
    this.jobRunning.set(true);
    this.water.post<any>(job.path, {}).subscribe({
      next: (r) => {
        this.jobRunning.set(false);
        this.notice.set({ tone: 'ok', text: `${job.done}.` });
        this.jobResult.set({ label: job.label, lines: this.flatten(r) });
        if (this.view() === 'ageing') this.defaulters.load();
        else this.orders.load();
      },
      error: (e) => {
        this.jobRunning.set(false);
        this.notice.set({ tone: 'error', text: `"${job.label}" did not run: ${errorText(e)}` });
      },
    });
  }

  /** A job's result as plain lines ("penalty · bills charged: 3"), skipping long lists. */
  private flatten(value: any, prefix = ''): string[] {
    if (value === null || value === undefined) return [];
    if (Array.isArray(value)) return [`${prefix}: ${value.length}`];
    if (typeof value !== 'object') return [`${prefix}: ${value}`];
    return Object.keys(value).flatMap((k) => {
      const words = k.replace(/([A-Z])/g, ' $1').toLowerCase();
      return this.flatten(value[k], prefix ? `${prefix} · ${words}` : words);
    });
  }

  // ---- defaulters -------------------------------------------------------------------------------------------------

  /** Every defaulter that matches the search and filters, fetched a page at a time, as a spreadsheet file. */
  exportDefaulters(): void {
    const query = { search: this.defaulters.search().trim(), ...this.defaulters.filters(), limit: 100 };
    const page = (skip: number): Observable<Page<WaterDefaulter>> =>
      this.water.get<Ageing>('/arrears/ageing', { ...query, skip }).pipe(map((a) => a.defaulters));
    this.exporting.set(true);
    page(0)
      .pipe(
        expand((p) => (p.skip + p.items.length < p.total && p.items.length ? page(p.skip + p.items.length) : EMPTY)),
        reduce((all, p) => all.concat(p.items), [] as WaterDefaulter[]),
      )
      .subscribe({
        next: (rows) => {
          this.exporting.set(false);
          downloadCsv(`water-defaulters-${todayIso()}`, rows, [
            { key: 'consumerNo', label: 'Consumer no' }, { key: 'consumerName', label: 'Name' }, { key: 'wardNumber', label: 'Ward' },
            { key: 'status', label: 'Status' }, { key: 'penalty', label: 'Penalty' }, { key: 'fees', label: 'Fees' }, { key: 'arrears', label: 'Arrears' },
            { key: 'current', label: 'Current' }, { key: 'totalDue', label: 'Total due' }, { key: 'oldestAgeDays', label: 'Oldest (days)' },
          ]);
        },
        error: (e) => {
          this.exporting.set(false);
          this.notice.set({ tone: 'error', text: `The list could not be downloaded: ${errorText(e)}` });
        },
      });
  }

  askWaiver(d: WaterDefaulter): void {
    this.defaulters.closePanel();
    this.waiverFor.set(d);
  }

  waiverSent(text: string | null): void {
    this.waiverFor.set(null);
    if (text) this.notice.set({ tone: 'ok', text });
  }

  refundSent(text: string | null): void {
    this.refunding.set(false);
    if (text) this.notice.set({ tone: 'ok', text });
  }

  // ---- orders --------------------------------------------------------------------------------------------------

  orderTag(o: WaterOrder): { tone: 'done' | 'pending' | 'problem' | 'neutral' | 'info'; text: string } {
    if (o.slaBreached) return { tone: 'problem', text: 'Late' };
    const label = this.orderStatuses.find((s) => s.value === o.status)?.label || o.status;
    const tone = ({ PENDING: 'pending', AWAITING_PAYMENT: 'pending', OPEN: 'info', LISTED: 'info', EXECUTED: 'done', COMPLETED: 'done' } as Record<string, any>)[o.status] || 'neutral';
    return { tone, text: label };
  }

  canRecord(o: WaterOrder): boolean {
    return o.status === 'PENDING' && o.orderType !== 'NOTICE' && this.can('field.execute');
  }

  proofSaved(text: string | null): void {
    this.proofFor.set(null);
    if (!text) return;
    this.notice.set({ tone: 'ok', text });
    this.orders.load();
  }

  reconnectionAsked(r: { tone: 'ok' | 'warn'; text: string } | null): void {
    this.reconnecting.set(false);
    if (!r) return;
    this.notice.set(r);
    this.orders.filters.set({ type: 'RECONNECTION', status: '' });
    this.orders.reload();
  }
}
