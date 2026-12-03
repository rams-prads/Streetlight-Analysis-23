import { Component, OnInit, inject, input, signal } from '@angular/core';
import { Router } from '@angular/router';
import { tap } from 'rxjs/operators';
import { FinAccess, FinCodeName, FinTrialRow, FinTrialSummary } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { DialogService } from '../../../core/services/dialog.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe } from '../../../shared/format/pj-format.pipes';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent,
  TagComponent,
} from '../../../shared/ui';
import { HEAD_TYPE, balanceText, errorText, paise, saveBlob, todayIso } from '../fin-utils';

type TrialPage = PjPage<FinTrialRow> & { summary: FinTrialSummary };

/** Trial balance by fund, to any date: every account used, and totals that must agree whatever is being searched. */
@Component({
  selector: 'app-fin-trial',
  standalone: true,
  imports: [IconComponent, PjDatePipe, FilterBarComponent, FieldComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent,
    ErrorStateComponent, TagComponent],
  templateUrl: './fin-trial.component.html',
})
export class FinTrialComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  private fin = inject(FinService);
  private dialog = inject(DialogService);
  private router = inject(Router);

  readonly funds = signal<FinCodeName[]>([]);
  readonly summary = signal<FinTrialSummary | null>(null);
  readonly types = Object.entries(HEAD_TYPE).map(([value, label]) => ({ value, label }));
  readonly today = todayIso();

  readonly list = new PjRegister<FinTrialRow, { asOf: string; fundId: string; headType: string; includeClosing: string }>(
    (q) => this.fin.get<TrialPage>('/books/trial-balance', q).pipe(tap((p) => this.summary.set(p.summary))),
    { asOf: '', fundId: '', headType: '', includeClosing: '' },
    {
      asOf: (v) => `Up to ${v}`,
      fundId: (v) => this.funds().find((f) => f.id === v)?.name || 'One fund',
      headType: (v) => HEAD_TYPE[v as keyof typeof HEAD_TYPE] || v,
      includeClosing: () => 'Before the year-end close',
    },
  );

  paise = paise;
  balance = balanceText;
  typeName = HEAD_TYPE;

  ngOnInit(): void {
    this.list.limit.set(50);
    this.fin.funds().subscribe({ next: (f) => this.funds.set(f), error: () => this.funds.set([]) });
    this.list.load();
  }

  openLedger(headId: string): void {
    this.router.navigate(['/modules/fin', 'ledger'], { queryParams: { headId } });
  }

  download(): void {
    const { asOf, fundId, includeClosing } = this.list.filters();
    this.fin.download('/books/trial-balance/export', { asOf, fundId, includeClosing }).subscribe({
      next: (b) => saveBlob(b, `trial-balance-${asOf || this.today}.csv`),
      error: (e) => this.dialog.showToast(errorText(e), 'error'),
    });
  }
}
