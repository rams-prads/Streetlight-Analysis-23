import { Component, OnInit, computed, signal } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { moneyShort, plural } from '../../../shared/format/pj-format';
import { ErrorStateComponent, PjSummaryRow, PjTone, SkeletonComponent, SummaryListComponent, TagComponent } from '../../../shared/ui';
import { PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { monthName, saveBlob } from '../fin-utils';
import { FinPanelsComponent } from './fin-register-panels.component';
import { FinRegisterScreen } from './fin-register-screen';

const BANDS: Record<string, { tone: PjTone; text: string }> = {
  GOOD: { tone: 'done', text: 'Good' }, WATCH: { tone: 'pending', text: 'Needs watching' },
  WEAK: { tone: 'problem', text: 'Weak' }, UNKNOWN: { tone: 'neutral', text: 'Not enough data' },
};

/** Financial health (FIN-F30): the index and what it is made of, then cash, budget, collections, bills, debt and compliance. */
@Component({
  selector: 'app-fin-health',
  standalone: true,
  imports: [IconComponent, ErrorStateComponent, SkeletonComponent, SummaryListComponent, TagComponent, PtxOutcomeComponent, FinPanelsComponent],
  templateUrl: './fin-health.component.html',
})
export class FinHealthComponent extends FinRegisterScreen implements OnInit {
  readonly data = signal<any>(null);
  readonly broken = signal(false);
  short = moneyShort;

  readonly band = computed(() => BANDS[this.data()?.health.band || 'UNKNOWN']);
  readonly figures = computed<PjSummaryRow[]>(() => {
    const d = this.data();
    return [
      { label: 'Cash and bank today', value: this.money(d.cash.total) },
      { label: `Own revenue in ${d.yearCode} so far`, value: this.money(d.ownSource.thisYear) + (d.ownSource.lastYearSamePeriod === null ? '' : ` (same days last year ${this.money(d.ownSource.lastYearSamePeriod)})`) },
      { label: 'Income, last twelve months', value: this.money(d.income.total) },
      { label: 'Expenditure, last twelve months', value: this.money(d.income.expenditure) },
    ];
  });
  readonly cash = computed<PjSummaryRow[]>(() => [
    ...this.data().cash.kinds.map((k: any) => ({ label: k.name, value: this.money(k.amount) })),
    { label: 'All cash and bank', value: this.money(this.data().cash.total) },
  ]);
  readonly bills = computed<PjSummaryRow[]>(() => [
    ...this.data().bills.buckets.map((b: any) => ({ label: b.label, value: `${this.money(b.amount)} · ${plural(b.count, 'bill')}` })),
    { label: 'All unpaid bills', value: `${this.money(this.data().bills.total)} · ${plural(this.data().bills.count, 'bill')}` },
  ]);
  readonly debt = computed<PjSummaryRow[]>(() => {
    const d = this.data().debt;
    return [
      { label: 'Loans outstanding', value: this.money(d.loans) }, { label: 'Bonds outstanding', value: this.money(d.bonds) },
      { label: 'Due in the next year', value: this.money(d.serviceNextYear) },
      { label: 'Surplus available a year, before interest and depreciation', value: this.money(d.surplusForService) },
      { label: 'Debt service cover', value: d.cover === null ? 'Nothing falls due' : `${d.cover} times` },
    ];
  });
  readonly compliance = computed<PjSummaryRow[]>(() => {
    const d = this.data();
    const c = d.compliance;
    const months = (list: string[]) => (list.length ? list.map(monthName).join(', ') : 'None');
    return [
      { label: 'GST returns not recorded as filed', value: months(c.gstMonthsNotFiled) },
      { label: 'GST payable', value: this.money(c.gstToPay) }, { label: 'Tax and cess deducted, to remit', value: this.money(c.deductionsToRemit) },
      { label: 'Salary deductions to remit', value: this.money(c.payrollDeductionsToRemit) },
      { label: 'Months ended and not closed', value: months(c.monthsNotClosed) },
      { label: 'Grant money released and unspent', value: this.money(d.grants.unspent) + (d.grants.lapsed ? ` · ${plural(d.grants.lapsed, 'grant')} past its last date` : '') },
    ];
  });

  ngOnInit(): void {
    this.refresh();
  }

  refresh(): void {
    this.broken.set(false);
    this.fin.get('/insights').subscribe({ next: (d) => this.data.set(d), error: (e) => { this.broken.set(true); this.failed(e); } });
  }

  tone(score: number | null): string {
    if (score === null) return '';
    return score >= 70 ? 'good' : score >= 40 ? 'watch' : 'weak';
  }

  value(i: any): string {
    if (i.value === null) return 'No data';
    return i.unit === '%' ? `${i.value}%` : `${i.value} ${i.unit}`;
  }

  limit(i: any): string {
    const unit = i.unit === '%' ? '%' : ` ${i.unit}`;
    return `${i.target}${unit} or ${i.target < i.floor ? 'less' : 'more'}`;
  }

  download(): void {
    this.fin.download('/insights/export').subscribe({ next: (b) => saveBlob(b, `financial-health-${this.data().asOf}.csv`), error: (e) => this.failed(e) });
  }

  weights(): void {
    const indicators = this.data().health.indicators;
    this.openForm({
      heading: 'Weights of the indicators', submit: 'Save', note: 'A weight of 0 leaves an indicator out of the index. The index averages those that have data.',
      fields: indicators.map((i: any) => ({ key: i.code, label: i.label, type: 'number' as const })),
      values: Object.fromEntries(indicators.map((i: any) => [i.code, i.weight])),
      send: (v) => this.put('/insights/indicators', { indicators: indicators.map((i: any) => ({ code: i.code, weight: Number(v[i.code]), floor: i.floor, target: i.target })) }),
      done: () => 'The weights are saved.',
    });
  }
}
