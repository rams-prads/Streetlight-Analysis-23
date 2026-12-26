import { Component, OnInit, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { FinAccess, FinAccrual, FinCloseSetup, FinPeriod, FinProvisionBill, FinYear, FinYearView } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe, PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, PjSummaryRow,
  SkeletonComponent, SkeletonRowsComponent, SummaryListComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinAccrualFormComponent } from '../dialogs/accrual-form/fin-accrual-form.component';
import { FinCloseRulesComponent } from '../dialogs/close-rules/fin-close-rules.component';
import { FinMonthPanelComponent } from '../dialogs/month-panel/fin-month-panel.component';
import { FinVoucherPanelComponent } from '../dialogs/voucher-panel/fin-voucher-panel.component';
import { FinYearDecisionComponent, YearStep } from '../dialogs/year-decision/fin-year-decision.component';
import { closeTag, day, errorText, monthName, voucherTag, who } from '../fin-utils';
import { withOthersText } from '../offices/fin-offices';
import { FinChecksComponent } from './fin-checks.component';
import { FinTabsComponent } from './fin-tabs.component';

/** Closing the books (FIN-F23, F24): month-end checks, accruals, and the year-end close with its provisions. */
@Component({
  selector: 'app-fin-closing',
  standalone: true,
  imports: [IconComponent, PjDatePipe, PjMoneyPipe, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, SkeletonComponent,
    EmptyStateComponent, ErrorStateComponent, TagComponent, SummaryListComponent, PtxOutcomeComponent, FinTabsComponent, FinChecksComponent,
    FinMonthPanelComponent, FinAccrualFormComponent, FinCloseRulesComponent, FinYearDecisionComponent, FinVoucherPanelComponent],
  templateUrl: './fin-closing.component.html',
})
export class FinClosingComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  readonly navigate = output<string>();
  private fin = inject(FinService);
  private route = inject(ActivatedRoute);

  readonly tab = signal('months');
  readonly tabs = [{ id: 'months', label: 'Month end' }, { id: 'accruals', label: 'Accruals' }, { id: 'year', label: 'Year end' }, { id: 'rules', label: 'Rules' }];
  readonly years = signal<FinYear[]>([]);
  readonly yearId = signal('');
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly failed = signal(false);

  readonly months = signal<FinPeriod[] | null>(null);
  readonly view = signal<FinYearView | null>(null);
  readonly setup = signal<FinCloseSetup | null>(null);

  readonly periodId = signal('');
  readonly monthOpen = signal(false);
  readonly accrualOpen = signal(false);
  readonly rulesOpen = signal(false);
  readonly step = signal<YearStep>('ask');
  readonly stepOpen = signal(false);
  readonly voucherId = signal('');
  readonly voucherOpen = signal(false);
  readonly chosen = signal<string[]>([]);
  readonly busy = signal(false);

  readonly accruals = new PjRegister<FinAccrual>((q) => this.fin.get<PjPage<FinAccrual>>('/closing/accruals', q), {});
  readonly provisions = new PjRegister<FinProvisionBill>((q) => this.fin.get<PjPage<FinProvisionBill>>(`/closing/years/${this.yearId()}/provisions`, q), {});

  readonly year = computed(() => this.years().find((y) => y.id === this.yearId()) || null);
  readonly ended = computed(() => {
    const y = this.year();
    return !!y && y.endDate < new Date().toISOString().slice(0, 10);
  });
  readonly ruleRows = computed<PjSummaryRow[]>(() => {
    const s = this.setup();
    if (!s) return [];
    const [m, d] = s.billCutoff.split('-').map(Number);
    return [
      { label: 'Bank reconciliation', value: s.requireReconciliation ? 'Must be approved before a close' : 'A missing one is only warned about' },
      { label: 'Bills of last year accepted until', value: new Date(2001, m - 1, d).toLocaleDateString('en-IN', { day: 'numeric', month: 'long' }) },
      { label: 'Provisions are held in', value: s.provisionHead ? `${s.provisionHead.code} ${s.provisionHead.name}` : 'Not chosen yet' },
    ];
  });

  monthName = monthName;
  withOthers = withOthersText;
  closeTag = closeTag;
  tagOf = voucherTag;
  date = day;
  who = who;

  constructor() {
    effect(() => {
      const tab = this.tab();
      const year = this.yearId();
      untracked(() => {
        if (tab === 'accruals') this.accruals.load();
        if (tab === 'rules') this.loadSetup();
        if (!year) return;
        if (tab === 'months') this.loadMonths();
        if (tab === 'year') this.loadYear();
      });
    });
  }

  ngOnInit(): void {
    this.accruals.limit.set(10);
    this.provisions.limit.set(10);
    const tab = this.route.snapshot.queryParamMap.get('tab');
    if (tab && this.tabs.some((t) => t.id === tab)) this.tab.set(tab);
    this.loadYears();
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  loadYears(): void {
    this.failed.set(false);
    this.fin.get<PjPage<FinYear>>('/years', { limit: 100 }).subscribe({
      next: (p) => {
        this.years.set(p.items);
        if (!this.yearId()) {
          // the earliest year that has ended and is not closed comes first: that is the one waiting for work
          const today = new Date().toISOString().slice(0, 10);
          const waiting = [...p.items].reverse().find((y) => y.endDate < today && y.closeStatus !== 'CLOSED');
          this.yearId.set((this.tab() === 'year' && waiting ? waiting : p.items.find((y) => y.isCurrent) || p.items[0])?.id || '');
        }
      },
      error: () => this.failed.set(true),
    });
  }

  loadMonths(): void {
    this.months.set(null);
    this.fin.get<FinPeriod[]>(`/years/${this.yearId()}/periods`).subscribe({ next: (m) => this.months.set(m), error: (e) => this.fail(e) });
  }

  loadYear(): void {
    this.view.set(null);
    this.chosen.set([]);
    this.fin.get<FinYearView>(`/closing/years/${this.yearId()}`).subscribe({
      next: (v) => {
        this.view.set(v);
        if (this.ended() && !v.closed) this.provisions.reload();
      },
      error: (e) => this.fail(e),
    });
  }

  loadSetup(): void {
    this.fin.get<FinCloseSetup>('/closing/setup').subscribe({ next: (s) => this.setup.set(s), error: (e) => this.fail(e) });
  }

  private fail(e: unknown): void {
    this.outcome.set({ tone: 'error', text: errorText(e) });
  }

  pickYear(id: string): void {
    this.outcome.set(null);
    this.yearId.set(id);
  }

  openMonth(p: FinPeriod): void {
    this.periodId.set(p.id);
    this.monthOpen.set(true);
  }

  /** A check's "Go there": a screen of its own, or another part of this one. */
  follow(section: string): void {
    this.monthOpen.set(false);
    if (section === 'closing') this.tab.set('year');
    else this.navigate.emit(section);
  }

  pick(id: string, on: boolean): void {
    this.chosen.update((l) => (on ? [...l, id] : l.filter((x) => x !== id)));
  }

  provide(): void {
    this.busy.set(true);
    this.outcome.set(null);
    this.fin.post<{ made: number }>(`/closing/years/${this.yearId()}/provisions`, { billIds: this.chosen() }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.outcome.set({ tone: 'ok', text: `${r.made} ${r.made === 1 ? 'provision was' : 'provisions were'} sent for approval.` });
        this.loadYear();
      },
      error: (e) => {
        this.busy.set(false);
        this.fail(e);
      },
    });
  }

  start(step: YearStep): void {
    this.step.set(step);
    this.stepOpen.set(true);
  }

  stepped(): void {
    this.fin.get<FinYearView>(`/closing/years/${this.yearId()}`).subscribe({ next: (v) => this.view.set(v) });
    this.loadYears();
  }

  accrued(number: string): void {
    this.outcome.set({ tone: 'ok', text: `Voucher ${number} was sent for approval.` });
    this.accruals.load();
  }

  openVoucher(id: string): void {
    this.voucherId.set(id);
    this.voucherOpen.set(true);
  }
}
