import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { Router } from '@angular/router';
import { tap } from 'rxjs/operators';
import { FinAccess, FinCodeName, FinTrialRow, FinTrialSummary } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { FinOffice } from '../offices/fin-offices';
import { DialogService } from '../../../core/services/dialog.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe } from '../../../shared/format/pj-format.pipes';
import { moneyExact, moneyShort } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent,

} from '../../../shared/ui';
import { HEAD_TYPE, balanceText, errorText, paise, saveBlob, todayIso } from '../fin-utils';

type TrialPage = PjPage<FinTrialRow> & { summary: FinTrialSummary };

/**
 * Trial balance by fund, to any date. It opens with the answer, whether the two sides agree, then one tab for each kind of
 * account with its total, and every account used; an account opens its ledger. The totals always cover the whole trial balance.
 */
@Component({
  selector: 'app-fin-trial',
  standalone: true,
  imports: [IconComponent, PjDatePipe, FilterBarComponent, FieldComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent,
    ErrorStateComponent],
  templateUrl: './fin-trial.component.html',
})
export class FinTrialComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  private fin = inject(FinService);
  private dialog = inject(DialogService);
  private router = inject(Router);

  readonly funds = signal<FinCodeName[]>([]);
  readonly offices = signal<FinOffice[]>([]);
  readonly summary = signal<FinTrialSummary | null>(null);
  readonly types = Object.entries(HEAD_TYPE).map(([value, label]) => ({ value, label }));
  readonly today = todayIso();

  readonly list = new PjRegister<FinTrialRow, { asOf: string; fundId: string; officeId: string; headType: string; includeClosing: string }>(
    (q) => this.fin.get<TrialPage>('/books/trial-balance', q).pipe(tap((p) => this.summary.set(p.summary))),
    { asOf: '', fundId: '', officeId: '', headType: '', includeClosing: '' },
    {
      asOf: (v) => `Up to ${v}`,
      fundId: (v) => this.funds().find((f) => f.id === v)?.name || 'One fund',
      officeId: (v) => this.offices().find((o) => o.id === v)?.name || 'One office',
      headType: (v) => HEAD_TYPE[v as keyof typeof HEAD_TYPE] || v,
      includeClosing: () => 'Before the year-end close',
    },
  );

  paise = paise;
  balance = balanceText;
  typeName = HEAD_TYPE;
  short = moneyShort;
  exact = moneyExact;

  /** All accounts, then one tab for each kind, in the order of the chart: what it holds, as it is normally read. */
  readonly kinds = computed(() => {
    const by = this.summary()?.byType ?? [];
    const all = by.reduce((s, k) => s + k.accounts, 0);
    const order: (keyof typeof HEAD_TYPE)[] = ['INCOME', 'EXPENSE', 'LIABILITY', 'ASSET'];
    return [{ value: '', label: 'All accounts', accounts: all, amount: null as number | null },
      ...order.filter((k) => by.some((b) => b.headType === k)).map((k) => {
        const b = by.find((x) => x.headType === k)!;
        return { value: k, label: HEAD_TYPE[k], accounts: b.accounts, amount: k === 'INCOME' || k === 'LIABILITY' ? -b.net : b.net };
      })];
  });

  diff(s: FinTrialSummary): number {
    return Math.abs(s.closingDebit - s.closingCredit);
  }

  /** One office's account with the others, as a sentence. */
  withOthers(w: NonNullable<FinTrialSummary['withOffices']>): string {
    if (!w.closing.amount) return `${w.officeName} and the other offices owe each other nothing.`;
    return w.closing.side === 'Dr' ? `The other offices owe ${w.officeName} ${moneyExact(w.closing.amount)}.` : `${w.officeName} owes the other offices ${moneyExact(w.closing.amount)}.`;
  }

  kind(value: string): void {
    this.list.setFilter('headType', value);
  }

  ngOnInit(): void {
    this.list.limit.set(50);
    this.fin.funds().subscribe({ next: (f) => this.funds.set(f), error: () => this.funds.set([]) });
    this.fin.officesInUse().subscribe({ next: (o) => this.offices.set(o), error: () => this.offices.set([]) });
    this.list.load();
  }

  openLedger(headId: string): void {
    const { fundId, officeId } = this.list.filters();
    this.router.navigate(['/modules/fin', 'ledger'], { queryParams: { headId, fundId: fundId || null, officeId: officeId || null } });
  }

  download(): void {
    const { asOf, fundId, officeId, includeClosing } = this.list.filters();
    this.fin.download('/books/trial-balance/export', { asOf, fundId, officeId, includeClosing }).subscribe({
      next: (b) => saveBlob(b, `trial-balance-${asOf || this.today}.csv`),
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }
}
