import { Component, OnInit, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { FinAccess, FinCodeName, FinReport, FinYear } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { FinOffice } from '../offices/fin-offices';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe } from '../../../shared/format/pj-format.pipes';
import { ErrorStateComponent, FieldComponent, PjPage, SkeletonComponent, TagComponent } from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinCashFlowSetupComponent } from '../dialogs/cashflow-setup/fin-cashflow-setup.component';
import { FinStatementNotesComponent } from '../dialogs/statement-notes/fin-statement-notes.component';
import { errorText, saveBlob, signed } from '../fin-utils';
import { FinTabsComponent } from './fin-tabs.component';

/** Financial statements (FIN-F25): the four statements from the ledger, by fund or all together, beside the year before. */
@Component({
  selector: 'app-fin-statements',
  standalone: true,
  imports: [IconComponent, PjDatePipe, FieldComponent, SkeletonComponent, ErrorStateComponent, TagComponent, PtxOutcomeComponent, FinTabsComponent,
    FinStatementNotesComponent, FinCashFlowSetupComponent],
  templateUrl: './fin-statements.component.html',
})
export class FinStatementsComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  private fin = inject(FinService);

  readonly tabs = [
    { id: 'income-expenditure', label: 'Income and expenditure' }, { id: 'balance-sheet', label: 'Balance sheet' },
    { id: 'receipts-payments', label: 'Receipts and payments' }, { id: 'cash-flow', label: 'Cash flow' },
  ];
  readonly kind = signal('income-expenditure');
  readonly years = signal<FinYear[]>([]);
  readonly funds = signal<FinCodeName[]>([]);
  readonly yearId = signal('');
  readonly fundId = signal('');
  readonly officeId = signal('');
  readonly offices = signal<FinOffice[]>([]);
  readonly accounts = signal(true);
  readonly report = signal<FinReport | null>(null);
  readonly problem = signal('');
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly notesOpen = signal(false);
  readonly setupOpen = signal(false);
  private request = 0;

  readonly columns = computed(() => this.report()?.columns || ['', '']);
  signed = signed;

  constructor() {
    effect(() => {
      this.kind();
      this.yearId();
      this.fundId();
      this.officeId();
      untracked(() => this.load());
    });
  }

  ngOnInit(): void {
    const today = new Date().toISOString().slice(0, 10);
    this.fin.get<PjPage<FinYear>>('/years', { limit: 100 }).subscribe({ next: (p) => this.years.set(p.items.filter((y) => y.startDate <= today)) });
    this.fin.funds().subscribe({ next: (f) => this.funds.set(f) });
    this.fin.officesInUse().subscribe({ next: (o) => this.offices.set(o), error: () => this.offices.set([]) });
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  private query(): { [key: string]: string } {
    return { yearId: this.yearId(), fundId: this.fundId(), officeId: this.officeId() };
  }

  load(): void {
    const id = ++this.request;
    this.report.set(null);
    this.problem.set('');
    this.fin.get<FinReport>(`/statements/${this.kind()}`, this.query()).subscribe({
      next: (r) => { if (id === this.request) this.report.set(r); },
      error: (e) => { if (id === this.request) this.problem.set(errorText(e)); },
    });
  }

  download(): void {
    const r = this.report();
    this.fin.download(`/statements/${this.kind()}/export`, this.query()).subscribe({
      next: (b) => saveBlob(b, `${this.kind()}-${r?.yearCode}.csv`),
      error: (e) => this.outcome.set({ tone: 'error', text: errorText(e) }),
    });
  }

  print(): void {
    window.print();
  }
}
