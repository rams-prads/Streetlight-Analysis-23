import { Component, OnInit, effect, inject, input, signal, untracked } from '@angular/core';
import { FinAccess, FinBankAccount, FinCodeName, FinMapRow, FinModuleCode, FinPostingModule, FinPostingSetup } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { PjDatePipe } from '../../../shared/format/pj-format.pipes';
import {
  EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonComponent, SkeletonRowsComponent,
  SummaryListComponent, TagComponent, PjSummaryRow,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinMapFormComponent } from '../dialogs/map-form/fin-map-form.component';
import { FinPostingModuleComponent } from '../dialogs/posting-module/fin-posting-module.component';
import { FinTabsComponent } from './fin-tabs.component';

/** Posting setup: from when module money posts, each module's fund and banks, and the account every kind of money goes to. */
@Component({
  selector: 'app-fin-posting-setup',
  standalone: true,
  imports: [PjDatePipe, SummaryListComponent, TagComponent, FilterBarComponent, PaginationComponent, SkeletonComponent, SkeletonRowsComponent,
    EmptyStateComponent, ErrorStateComponent, PtxOutcomeComponent, FinTabsComponent, FinMapFormComponent, FinPostingModuleComponent],
  templateUrl: './fin-posting-setup.component.html',
})
export class FinPostingSetupComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  private fin = inject(FinService);

  readonly setup = signal<FinPostingSetup | null>(null);
  readonly failed = signal(false);
  readonly funds = signal<FinCodeName[]>([]);
  readonly functions = signal<FinCodeName[]>([]);
  readonly banks = signal<FinBankAccount[]>([]);
  readonly module = signal('PTX');
  readonly moduleTabs = [{ id: 'PTX', label: 'Property Tax' }, { id: 'WTR', label: 'Water' }, { id: 'TRL', label: 'Trade Licences' }, { id: 'UCH', label: 'User Charges' }];
  readonly editing = signal<FinPostingModule | null>(null);
  readonly editOpen = signal(false);
  readonly mapRow = signal<FinMapRow | null>(null);
  readonly mapOpen = signal(false);
  readonly outcome = signal<PtxOutcome | null>(null);

  readonly map = new PjRegister<FinMapRow>((q) => this.fin.get<PjPage<FinMapRow>>('/postings/map', { ...q, module: this.module() }), {});

  constructor() {
    effect(() => {
      this.module();
      untracked(() => this.map.reload());
    });
  }

  ngOnInit(): void {
    this.map.limit.set(50);
    this.fin.funds().subscribe((f) => this.funds.set(f));
    this.fin.functions().subscribe((f) => this.functions.set(f));
    this.fin.get<PjPage<FinBankAccount>>('/bank-accounts', { limit: 100 }).subscribe((p) => this.banks.set(p.items));
    this.load();
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  load(): void {
    this.failed.set(false);
    this.fin.get<FinPostingSetup>('/postings/setup').subscribe({ next: (s) => this.setup.set(s), error: () => this.failed.set(true) });
  }

  current(): FinPostingModule | null {
    return this.setup()?.modules.find((m) => m.code === this.module()) || null;
  }

  rows(m: FinPostingModule): PjSummaryRow[] {
    const find = (list: { id: string }[], id: string | null) => list.find((x) => x.id === id) as any;
    return [
      { label: 'Fund', value: find(this.funds(), m.fundId)?.name || 'Not chosen' },
      { label: 'Function', value: find(this.functions(), m.functionId)?.name || 'Not chosen' },
      { label: 'Counter deposits go to', value: find(this.banks(), m.remittanceBankId)?.label || 'Not chosen' },
      { label: 'Online settlements go to', value: find(this.banks(), m.onlineBankId)?.label || 'Not chosen' },
    ];
  }

  moduleCode(): FinModuleCode {
    return this.module() as FinModuleCode;
  }

  edit(m: FinPostingModule | null): void {
    this.editing.set(m);
    this.editOpen.set(true);
  }

  openMap(row: FinMapRow): void {
    if (!this.can('postings.setup')) return;
    this.mapRow.set(row);
    this.mapOpen.set(true);
  }

  saved(): void {
    this.editOpen.set(false);
    this.mapOpen.set(false);
    this.outcome.set({ tone: 'ok', text: 'Saved.' });
    this.load();
    this.map.load();
  }
}
