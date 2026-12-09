import { Component, OnInit, computed, inject, input, signal } from '@angular/core';
import { FinAccess, FinBillSetup, FinRule } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import {
  EmptyStateComponent, ErrorStateComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, PjSummaryRow, SkeletonComponent, SkeletonRowsComponent,
  SummaryListComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinBillSettingsComponent } from '../dialogs/bill-settings/fin-bill-settings.component';
import { FinRuleFormComponent } from '../dialogs/rule-form/fin-rule-form.component';

const OVERSPEND: Record<string, string> = { BLOCK: 'Refused', ESCALATE: 'The commissioner may allow it, with a reason', OFF: 'Not checked' };

/** Bills and deductions setup: the budget rule, pre-audit points and every deduction made from bills. */
@Component({
  selector: 'app-fin-bill-setup',
  standalone: true,
  imports: [IconComponent, PjMoneyPipe, SummaryListComponent, TagComponent, FilterBarComponent, PaginationComponent, SkeletonComponent, SkeletonRowsComponent,
    EmptyStateComponent, ErrorStateComponent, PtxOutcomeComponent, FinBillSettingsComponent, FinRuleFormComponent],
  templateUrl: './fin-bill-setup.component.html',
})
export class FinBillSetupComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  private fin = inject(FinService);

  readonly setup = signal<FinBillSetup | null>(null);
  readonly failed = signal(false);
  readonly settingsOpen = signal(false);
  readonly rule = signal<FinRule | null>(null);
  readonly ruleOpen = signal(false);
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly list = new PjRegister<FinRule>((q) => this.fin.get<PjPage<FinRule>>('/deduction-rules', q), {});

  readonly rows = computed<PjSummaryRow[]>(() => {
    const s = this.setup();
    if (!s) return [];
    const points = Object.values(s.checklist).reduce((n, x) => n + x.length, 0);
    return [
      { label: 'Beyond the budget', value: OVERSPEND[s.overspend] },
      { label: 'Owed on passed bills', value: s.creditorHead ? `${s.creditorHead.code} ${s.creditorHead.name}` : 'Not chosen' },
      { label: 'Pre-audit points', value: String(points) },
    ];
  });

  ngOnInit(): void {
    this.list.limit.set(20);
    this.list.load();
    this.load();
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  load(): void {
    this.failed.set(false);
    this.fin.get<FinBillSetup>('/bills/setup').subscribe({ next: (s) => this.setup.set(s), error: () => this.failed.set(true) });
  }

  openRule(r: FinRule | null): void {
    if (!this.can('bills.setup')) return;
    this.rule.set(r);
    this.ruleOpen.set(true);
  }

  saved(text: string): void {
    this.settingsOpen.set(false);
    this.ruleOpen.set(false);
    this.outcome.set({ tone: 'ok', text });
    this.load();
    this.list.load();
  }
}
