import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { FinAccess, FinBudget, FinBudgetLine, FinYear } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import { moneyExact } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonComponent,
  SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinBudgetImportComponent } from '../dialogs/budget-import/fin-budget-import.component';
import { FinBudgetLineComponent } from '../dialogs/budget-line/fin-budget-line.component';
import { FinResolutionComponent, FinStep } from '../dialogs/resolution/fin-resolution.component';
import { budgetTag, day, errorText, who } from '../fin-utils';

/** Budget estimates (FIN-F04): prepared line by line or from a file, then approved by the Standing Committee and the Council. */
@Component({
  selector: 'app-fin-budget-estimates',
  standalone: true,
  imports: [PjMoneyPipe, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonComponent, SkeletonRowsComponent,
    EmptyStateComponent, ErrorStateComponent, TagComponent, PtxOutcomeComponent, FinBudgetLineComponent, FinBudgetImportComponent, FinResolutionComponent],
  templateUrl: './fin-budget-estimates.component.html',
})
export class FinBudgetEstimatesComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  private fin = inject(FinService);

  readonly versions = signal<FinBudget[] | null>(null);
  readonly failed = signal(false);
  readonly years = signal<FinYear[]>([]);
  readonly yearId = signal('');
  readonly chosen = signal('');
  readonly busy = signal(false);
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly lineOpen = signal(false);
  readonly editing = signal<FinBudgetLine | null>(null);
  readonly importOpen = signal(false);
  readonly stepOpen = signal(false);
  readonly step = signal<FinStep>('committee');

  readonly budget = computed(() => this.versions()?.find((b) => b.id === this.chosen()) || this.versions()?.[0] || null);
  readonly canStart = computed(() => this.can('budget.prepare') && !!this.versions() && !this.versions()!.some((b) => ['DRAFT', 'SUBMITTED', 'COMMITTEE'].includes(b.status)));

  readonly lines = new PjRegister<FinBudgetLine, { headType: string }>(
    (q) => this.fin.get<PjPage<FinBudgetLine>>(`/budgets/${this.budget()!.id}/lines`, q), { headType: '' },
    { headType: (v) => this.typeOptions.find((o) => o.value === v)?.label || v });
  readonly typeOptions = [{ value: '', label: 'Any' }, { value: 'INCOME', label: 'Income' }, { value: 'EXPENSE', label: 'Expenditure' }, { value: 'ASSET', label: 'Capital' }];

  tagOf = budgetTag;
  money = moneyExact;

  ngOnInit(): void {
    this.lines.limit.set(20);
    this.fin.get<PjPage<FinYear>>('/years', { limit: 20 }).subscribe({
      next: (p) => {
        this.years.set(p.items);
        this.yearId.set((p.items.find((y) => y.isCurrent) || p.items[0])?.id || '');
        this.load();
      },
      error: () => this.failed.set(true),
    });
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  load(keep = ''): void {
    this.failed.set(false);
    this.fin.get<PjPage<FinBudget>>('/budgets', { yearId: this.yearId(), limit: 50 }).subscribe({
      next: (p) => {
        this.versions.set(p.items);
        this.chosen.set(keep || p.items[0]?.id || '');
        if (this.budget()) this.lines.reload();
      },
      error: () => this.failed.set(true),
    });
  }

  pickYear(id: string): void {
    this.yearId.set(id);
    this.versions.set(null);
    this.outcome.set(null);
    this.load();
  }

  pickVersion(id: string): void {
    this.chosen.set(id);
    this.lines.reload();
  }

  describe(b: FinBudget): string {
    const approvals = [b.committeeRef && `Standing Committee: ${b.committeeRef}, ${day(b.committeeDate)}`,
      b.councilRef && `Council: ${b.councilRef}, ${day(b.councilDate)}`].filter(Boolean).join(' · ');
    return approvals || `Prepared by ${who(b.preparedBy)}`;
  }

  private act(path: string, done: (b: FinBudget) => string): void {
    this.busy.set(true);
    this.fin.post<FinBudget>(path, {}).subscribe({
      next: (b) => {
        this.busy.set(false);
        this.outcome.set({ tone: 'ok', text: done(b) });
        this.load(b.id);
      },
      error: (e) => {
        this.busy.set(false);
        this.outcome.set({ tone: 'error', text: errorText(e) });
      },
    });
  }

  start(): void {
    this.busy.set(true);
    this.fin.post<FinBudget>('/budgets', { yearId: this.yearId() }).subscribe({
      next: (b) => {
        this.busy.set(false);
        this.outcome.set({ tone: 'ok', text: b.kind === 'REVISED' ? 'Revised estimates started from the budget in force.' : 'Estimates started. Add the lines or load a file.' });
        this.load(b.id);
      },
      error: (e) => {
        this.busy.set(false);
        this.outcome.set({ tone: 'error', text: errorText(e) });
      },
    });
  }

  projections(): void {
    this.act(`/budgets/${this.budget()!.id}/projections`, (b) => b.loaded ? `${b.loaded} revenue lines added from the modules that bill and collect.` : 'No new module revenue to add.');
  }

  submit(): void {
    this.act(`/budgets/${this.budget()!.id}/submit`, () => 'The estimates are with the Standing Committee.');
  }

  openLine(l: FinBudgetLine | null): void {
    this.editing.set(l);
    this.lineOpen.set(true);
  }

  openStep(step: FinStep): void {
    this.step.set(step);
    this.stepOpen.set(true);
  }

  saved(b: FinBudget, text = 'Saved.'): void {
    this.lineOpen.set(false);
    this.importOpen.set(false);
    this.stepOpen.set(false);
    this.outcome.set({ tone: 'ok', text: b.loaded !== undefined ? `${b.loaded} lines loaded.` : text });
    this.versions.update((v) => (v || []).map((x) => (x.id === b.id ? b : x)));
    this.load(b.id);
  }
}
