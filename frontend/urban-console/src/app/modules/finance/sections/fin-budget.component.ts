import { Component, OnInit, effect, inject, input, signal, untracked } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { tap } from 'rxjs/operators';
import { FinAccess, FinCodeName, FinCommitment, FinMove, FinPositionPage, FinPositionRow } from '../../../core/models/fin.model';
import { FinService } from '../../../core/services/fin.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { PjDatePipe, PjMoneyPipe } from '../../../shared/format/pj-format.pipes';
import { moneyExact } from '../../../shared/format/pj-format';
import {
  EmptyStateComponent, ErrorStateComponent, FieldComponent, FilterBarComponent, PaginationComponent, PjPage, PjRegister, SkeletonRowsComponent, TagComponent,
} from '../../../shared/ui';
import { PtxOutcome, PtxOutcomeComponent } from '../../property-tax/shared/ptx-register';
import { FinCommitmentFormComponent } from '../dialogs/commitment-form/fin-commitment-form.component';
import { FinCommitmentPanelComponent } from '../dialogs/commitment-panel/fin-commitment-panel.component';
import { FinMoveFormComponent } from '../dialogs/move-form/fin-move-form.component';
import { FinMovePanelComponent } from '../dialogs/move-panel/fin-move-panel.component';
import { COMMITMENT_KIND, errorText, moveTag, saveBlob } from '../fin-utils';
import { FinBudgetEstimatesComponent } from './fin-budget-estimates.component';
import { FinTabsComponent } from './fin-tabs.component';

/** Budget (FIN-F04, F05): how each line stands, the estimates, orders that have set money aside, and money moved between lines. */
@Component({
  selector: 'app-fin-budget',
  standalone: true,
  imports: [IconComponent, PjDatePipe, PjMoneyPipe, FieldComponent, FilterBarComponent, PaginationComponent, SkeletonRowsComponent, EmptyStateComponent,
    ErrorStateComponent, TagComponent, PtxOutcomeComponent, FinTabsComponent, FinBudgetEstimatesComponent, FinCommitmentFormComponent,
    FinCommitmentPanelComponent, FinMoveFormComponent, FinMovePanelComponent],
  templateUrl: './fin-budget.component.html',
})
export class FinBudgetComponent implements OnInit {
  readonly access = input.required<FinAccess>();
  private fin = inject(FinService);
  private route = inject(ActivatedRoute);

  readonly tab = signal('position');
  readonly tabs = [{ id: 'position', label: 'Against spending' }, { id: 'estimates', label: 'Estimates' }, { id: 'orders', label: 'Orders' }, { id: 'moves', label: 'Moves between lines' }];
  readonly funds = signal<FinCodeName[]>([]);
  readonly summary = signal<FinPositionPage | null>(null);
  readonly orderOpen = signal(false);
  readonly moveOpen = signal(false);
  readonly outcome = signal<PtxOutcome | null>(null);
  readonly orderOptions = [{ value: '', label: 'Any' }, { value: 'OPEN', label: 'Open' }, { value: 'CLOSED', label: 'Closed' }];

  readonly position = new PjRegister<FinPositionRow, { fundId: string }>(
    (q) => this.fin.get<FinPositionPage>('/budget/position', q).pipe(tap((p) => this.summary.set(p))), { fundId: '' },
    { fundId: (v) => this.funds().find((f) => f.id === v)?.name || v });
  readonly orders = new PjRegister<FinCommitment, { status: string }>((q) => this.fin.get<PjPage<FinCommitment>>('/commitments', q), { status: '' },
    { status: (v) => this.orderOptions.find((o) => o.value === v)?.label || v });
  readonly moves = new PjRegister<FinMove>((q) => this.fin.get<PjPage<FinMove>>('/reappropriations', q), {});

  tagOf = moveTag;
  money = moneyExact;
  kind = COMMITMENT_KIND;

  constructor() {
    effect(() => {
      const tab = this.tab();
      untracked(() => {
        if (tab === 'position') this.position.load();
        if (tab === 'orders') this.orders.load();
        if (tab === 'moves') this.moves.load();
      });
    });
  }

  ngOnInit(): void {
    for (const r of [this.position, this.orders, this.moves]) r.limit.set(20);
    this.fin.funds().subscribe((f) => this.funds.set(f));
    const tab = this.route.snapshot.queryParamMap.get('tab');
    if (tab && this.tabs.some((t) => t.id === tab)) this.tab.set(tab);
  }

  can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  export(): void {
    this.fin.download('/budget/position/export', { fundId: this.position.filters().fundId }).subscribe({
      next: (b) => saveBlob(b, `budget-position-${this.summary()?.yearCode}.csv`),
      error: (e) => this.outcome.set({ tone: 'error', text: errorText(e) }),
    });
  }

  orderSaved(c: FinCommitment): void {
    this.orderOpen.set(false);
    this.outcome.set({ tone: 'ok', text: `Order ${c.number} recorded; ${moneyExact(c.amount)} is set aside.` });
    this.orders.reload();
  }

  moveSaved(m: FinMove): void {
    this.moveOpen.set(false);
    this.outcome.set({ tone: 'ok', text: `${m.number} is waiting for someone else to approve it.` });
    this.moves.reload();
  }
}
