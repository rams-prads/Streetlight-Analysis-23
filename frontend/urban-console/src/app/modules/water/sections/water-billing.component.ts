import { Component, Input, OnInit, inject, signal } from '@angular/core';
import { KeyValuePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { EMPTY, Observable, expand, reduce } from 'rxjs';
import { Page } from '../../../core/models/ptx.model';
import { RouteProgress, WaterAccess, WaterBill } from '../../../core/models/water.model';
import { WaterService } from '../../../core/services/water.service';
import { WaterI18nService } from '../../../core/services/water-i18n.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { dateText } from '../../../shared/format/pj-format';
import { PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import {
  ConfirmDialogComponent, EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent,
  SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent, PtxRegister } from '../../property-tax/shared/ptx-register';
import { WaterBillPanelComponent, billBasisText, billTag } from '../dialogs/bill-panel/water-bill-panel.component';
import { WaterDocumentComponent } from '../water-document.component';
import { downloadCsv, errorText } from '../water-utils';

/**
 * Bills (WB-23..WB-26) and tariffs (WB-20..WB-22). The bill register follows the PUROJAS layout (spec 7.2): search, filters
 * as chips, paging, and a record panel that opens the bill as printed. The bill run and the tariffs keep their layout in the
 * new style. Outcomes show on the page, never in a toast.
 */
@Component({
  selector: 'app-water-billing',
  standalone: true,
  imports: [
    FormsModule, KeyValuePipe, IconComponent, PjMoneyPipe, FilterBarComponent, FieldComponent, TagComponent, SkeletonRowsComponent,
    EmptyStateComponent, ErrorStateComponent, PaginationComponent, ConfirmDialogComponent, PtxOutcomeComponent, WaterBillPanelComponent,
    WaterDocumentComponent,
  ],
  templateUrl: './water-billing.component.html',
})
export class WaterBillingComponent implements OnInit {
  @Input() access!: WaterAccess;
  /** The part of the screen chosen in the sidebar (the :view of the route). */
  @Input() part = '';
  private water = inject(WaterService);
  i18n = inject(WaterI18nService);
  readonly dateText = dateText;
  readonly basisText = billBasisText;
  readonly tagOf = billTag;

  readonly view = signal<'bills' | 'run' | 'tariffs'>('bills');
  readonly notice = signal<PtxOutcome | null>(null);
  readonly basisOptions = [
    { value: '', label: 'Any' },
    { value: 'ACTUAL', label: 'From the meter reading' },
    { value: 'AVERAGE', label: 'Estimated from past use' },
    { value: 'FLAT', label: 'Flat rate' },
  ];

  readonly bills = new PtxRegister(
    (q) => this.water.get<Page<WaterBill>>('/bills', q),
    { cycle: '', basis: '' },
    {
      cycle: (v) => `Cycle ${v}`,
      basis: (v) => this.basisOptions.find((o) => o.value === v)?.label || v,
    },
  );
  readonly doc = signal<WaterBill | null>(null);
  readonly exporting = signal(false);

  // the bill run
  cycle = '';
  billDate = '';
  readonly routes = signal<RouteProgress[]>([]);
  pickedRoutes: { [id: string]: boolean } = {};
  readonly runResult = signal<any>(null);
  readonly runs = new PtxRegister((q) => this.water.get<Page<any>>('/billing/runs', q), {});
  readonly running = signal(false);
  readonly askingRun = signal(false);

  // tariffs
  readonly tariffs = signal<any[]>([]);
  proposal: any = {};
  readonly proposalTried = signal(false);
  calc: any = { categoryCode: '', consumptionKl: 20, isMetered: true, pipeSizeMm: 15 };
  readonly calcResult = signal<any>(null);

  ngOnInit(): void {
    if (this.part === 'tariffs' || (this.part === 'run' && this.can('billing.run'))) this.view.set(this.part as 'tariffs' | 'run');
    this.calc.categoryCode = this.access.categories[0]?.code || '';
    this.resetProposal();
    // The newest bills come first; the current cycle is often not billed yet, so it is not a default filter.
    if (this.view() === 'bills') this.bills.load();
    this.water.get('/cycles/current').subscribe({
      next: (c) => {
        this.cycle = c.cycle;
        this.water.routes(c.cycle).subscribe({ next: (r) => this.routes.set(r), error: () => this.routes.set([]) });
      },
    });
    if (this.view() === 'run') this.loadRuns();
    if (this.view() === 'tariffs') this.loadTariffs();
  }

  can(p: string): boolean {
    return this.access.permissions.includes(p);
  }

  categoryName(code: string): string {
    const c = this.access.categories.find((x) => x.code === code);
    return c ? (this.i18n.lang() === 'te' ? c.nameTe : c.nameEn) : code;
  }

  // ---- bills ---------------------------------------------------------------------------------------------------

  showBill(b: WaterBill): void {
    this.bills.closePanel();
    this.water.bill(b.billNo).subscribe({
      next: (full) => this.doc.set(full),
      error: (e) => this.notice.set({ tone: 'error', text: `Bill ${b.billNo} could not be opened: ${errorText(e)}` }),
    });
  }

  /** Every bill that matches the search and filters, fetched a page at a time, as a spreadsheet file. */
  exportBills(): void {
    const query = { search: this.bills.search().trim(), ...this.bills.filters(), limit: 100 };
    const page = (skip: number): Observable<Page<WaterBill>> => this.water.get<Page<WaterBill>>('/bills', { ...query, skip });
    this.exporting.set(true);
    page(0)
      .pipe(
        expand((p) => (p.skip + p.items.length < p.total && p.items.length ? page(p.skip + p.items.length) : EMPTY)),
        reduce((all, p) => all.concat(p.items), [] as WaterBill[]),
      )
      .subscribe({
        next: (rows) => {
          this.exporting.set(false);
          downloadCsv(`water-bills-${this.bills.filters()['cycle'] || 'all'}`, rows, [
            { key: 'billNo', label: 'Bill no' }, { key: 'consumerNo', label: 'Consumer no' }, { key: 'consumerName', label: 'Name' },
            { key: 'cycle', label: 'Cycle' }, { key: 'basis', label: 'Basis' }, { key: 'consumptionKl', label: 'kL' },
            { key: 'currentDemand', label: 'Current demand' }, { key: 'arrears', label: 'Arrears' }, { key: 'penalty', label: 'Penalty' },
            { key: 'totalPayable', label: 'Total payable' }, { key: 'dueDate', label: 'Due date' },
          ]);
        },
        error: (e) => {
          this.exporting.set(false);
          this.notice.set({ tone: 'error', text: `The bills could not be downloaded: ${errorText(e)}` });
        },
      });
  }

  // ---- the bill run ----------------------------------------------------------------------------------------------

  loadRuns(): void {
    this.runs.reload();
  }

  pickedCount(): number {
    return Object.keys(this.pickedRoutes).filter((k) => this.pickedRoutes[k]).length;
  }

  run(): void {
    this.askingRun.set(false);
    const routeIds = Object.keys(this.pickedRoutes).filter((k) => this.pickedRoutes[k]);
    this.running.set(true);
    this.water.post<any>('/billing/run', { cycle: this.cycle, routeIds, billDate: this.billDate || null }).subscribe({
      next: (r) => {
        this.running.set(false);
        this.runResult.set(r);
        this.loadRuns();
      },
      error: (e) => {
        this.running.set(false);
        this.notice.set({ tone: 'error', text: `No bills were raised: ${errorText(e)}` });
      },
    });
  }

  runTag(status: string): { tone: 'done' | 'pending' | 'problem' | 'neutral'; text: string } {
    if (status === 'DONE') return { tone: 'done', text: 'Finished' };
    if (status === 'FAILED') return { tone: 'problem', text: 'Stopped' };
    if (status === 'RUNNING') return { tone: 'pending', text: 'Running' };
    return { tone: 'neutral', text: (status || '').toLowerCase() };
  }

  // ---- tariffs ------------------------------------------------------------------------------------------------

  loadTariffs(): void {
    this.water.get('/tariffs').subscribe({
      next: (t) => this.tariffs.set(t),
      error: (e) => this.notice.set({ tone: 'error', text: `The tariffs could not be loaded: ${errorText(e)}` }),
    });
  }

  tariffTag(t: any): { tone: 'done' | 'pending' | 'problem' | 'neutral'; text: string } {
    if (t.inForce) return { tone: 'done', text: 'In force' };
    if (t.status === 'PENDING_APPROVAL') return { tone: 'pending', text: 'Waiting for approval' };
    if (t.status === 'REJECTED') return { tone: 'problem', text: 'Turned down' };
    if (t.status === 'APPROVED' && t.effectiveFrom && new Date(t.effectiveFrom).getTime() > Date.now()) return { tone: 'pending', text: `Starts ${dateText(t.effectiveFrom)}` };
    return { tone: 'neutral', text: 'Replaced' };
  }

  resetProposal(): void {
    this.proposalTried.set(false);
    this.proposal = { categoryCode: this.access.categories[0]?.code || '', effectiveFrom: '', slabs: [{ uptoKl: 15, ratePerKl: 7 }, { uptoKl: null, ratePerKl: 20 }],
      flat: [{ size: 15, rate: 150 }], minimumCharge: 0, fixedCharge: 0, cessPercent: 0, freeAllowanceKl: 0, orderReference: '', reason: '' };
  }

  copyTariff(t: any): void {
    this.proposalTried.set(false);
    this.proposal = { categoryCode: t.categoryCode, effectiveFrom: '', slabs: t.slabs.map((s: any) => ({ ...s })),
      flat: Object.keys(t.flatRates).map((k) => ({ size: Number(k), rate: t.flatRates[k] })), minimumCharge: t.minimumCharge,
      fixedCharge: t.fixedCharge, cessPercent: t.cessPercent, freeAllowanceKl: t.freeAllowanceKl, orderReference: '', reason: '' };
    document.getElementById('wtr-tariff-form')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  proposalError(field: 'from' | 'reason'): string {
    if (!this.proposalTried()) return '';
    if (field === 'from' && !this.proposal.effectiveFrom) return 'Enter the date the new rates start';
    if (field === 'reason' && (this.proposal.reason || '').trim().length < 5) return 'Say why the rates change (5 letters or more)';
    return '';
  }

  propose(): void {
    this.proposalTried.set(true);
    if (this.proposalError('from') || this.proposalError('reason')) return;
    const p = this.proposal;
    const flatRates: { [k: string]: number } = {};
    p.flat.filter((f: any) => f.size).forEach((f: any) => (flatRates[String(f.size)] = Number(f.rate)));
    const body = { categoryCode: p.categoryCode, effectiveFrom: p.effectiveFrom, reason: p.reason, orderReference: p.orderReference || null,
      slabs: p.slabs.map((s: any) => ({ uptoKl: s.uptoKl === '' || s.uptoKl === null ? null : Number(s.uptoKl), ratePerKl: Number(s.ratePerKl) })),
      flatRates, minimumCharge: Number(p.minimumCharge), fixedCharge: Number(p.fixedCharge), cessPercent: Number(p.cessPercent),
      freeAllowanceKl: Number(p.freeAllowanceKl) };
    this.water.post<any>('/tariffs', body).subscribe({
      next: (t) => {
        this.notice.set({ tone: 'ok', text: `Version ${t.version} of the ${this.categoryName(t.categoryCode)} tariff is sent to the Commissioner for approval.` });
        this.resetProposal();
        this.loadTariffs();
      },
      error: (e) => this.notice.set({ tone: 'error', text: `The tariff was not sent: ${errorText(e)}` }),
    });
  }

  calculate(): void {
    this.water.post('/tariffs/preview', { ...this.calc, consumptionKl: Number(this.calc.consumptionKl), pipeSizeMm: Number(this.calc.pipeSizeMm) }).subscribe({
      next: (r) => this.calcResult.set(r),
      error: (e) => this.notice.set({ tone: 'error', text: `The bill could not be worked out: ${errorText(e)}` }),
    });
  }
}
