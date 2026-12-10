import { Component, OnInit, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { forkJoin } from 'rxjs';
import { FinAccess, FinCodeName, FinVoucher, FinYear } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe } from '../../../shared/format/pj-format.pipes';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent,
  TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinCsvLoadComponent } from '../dialogs/csv-load/fin-csv-load.component';
import { FinYearFormComponent } from '../dialogs/year-form/fin-year-form.component';
import { FinYearPanelComponent } from '../dialogs/year-panel/fin-year-panel.component';
import { closeTag, errorText } from '../fin-utils';

/** Financial years: open one, load its opening balances as a voucher for approval, close months. */
@Component({
  selector: 'app-fin-years',
  standalone: true,
  imports: [FormsModule, IconComponent, PjDatePipe, FilterBarComponent, FieldComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent,
    ErrorStateComponent, TagComponent, PtxOutcomeComponent, FinYearPanelComponent, FinYearFormComponent, FinCsvLoadComponent],
  templateUrl: './fin-years.component.html',
})
export class FinYearsComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  private fin = inject(FinService);
  private router = inject(Router);
  close = closeTag;

  readonly list = new PjRegister<FinYear>((q) => this.fin.get<PjPage<FinYear>>('/years', q), {});
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly newOpen = signal(false);

  readonly openingFor = signal<FinYear | null>(null);
  readonly openingBusy = signal(false);
  readonly openingProblem = signal('');
  readonly funds = signal<FinCodeName[]>([]);
  readonly functions = signal<FinCodeName[]>([]);
  fundId = '';
  functionId = '';

  ngOnInit(): void {
    this.list.limit.set(10);
    this.list.load();
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  yearAdded(code: string): void {
    this.newOpen.set(false);
    this.outcome.set({ tone: 'ok', text: `The financial year ${code} is open.` });
    this.list.load();
  }

  startOpening(year: FinYear): void {
    this.list.closePanel();
    this.openingProblem.set('');
    forkJoin({ funds: this.fin.funds(), functions: this.fin.functions() }).subscribe({
      next: (r) => {
        this.funds.set(r.funds);
        this.functions.set(r.functions);
        this.fundId = r.funds[0]?.id || '';
        this.functionId = r.functions[0]?.id || '';
        this.openingFor.set(year);
      },
      error: (e) => this.outcome.set({ tone: 'error', text: errorText(e) }),
    });
  }

  loadOpening(csv: string): void {
    const year = this.openingFor()!;
    this.openingBusy.set(true);
    this.openingProblem.set('');
    this.fin.post<FinVoucher>('/opening-balances', { fundId: this.fundId, yearId: year.id, functionId: this.functionId, csv }).subscribe({
      next: (v) => {
        this.openingBusy.set(false);
        this.openingFor.set(null);
        this.router.navigate(['/modules/fin', 'vouchers'], { queryParams: { id: v.id } });
      },
      error: (e) => {
        this.openingBusy.set(false);
        this.openingProblem.set(errorText(e));
      },
    });
  }
}
