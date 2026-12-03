import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Observable, forkJoin } from 'rxjs';
import { FinBudget, FinBudgetLine, FinCodeName, FinHead } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';

/** One estimate: what is expected or allowed on an account, for a function, from a fund. */
@Component({
  selector: 'app-fin-budget-line',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, FinHeadPickerComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="line() ? 'Change an estimate' : 'Add an estimate'" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-budget-line" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        @if (line(); as l) {
          <p><b>{{ l.accountName }}</b><span class="fin-note">{{ l.accountCode }} · {{ l.functionName }} · {{ l.fundName }}</span></p>
        } @else {
          <pj-field label="Fund"><select class="pj-input" name="fund" [(ngModel)]="fundId">@for (f of funds(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select></pj-field>
          <pj-field label="Kind of estimate">
            <select class="pj-input" name="type" [(ngModel)]="type" (ngModelChange)="head.set(null)">
              <option value="EXPENSE">Expenditure</option><option value="ASSET">Capital works and assets</option><option value="INCOME">Income</option>
            </select>
          </pj-field>
          <pj-field label="Account">
            @for (t of [type]; track t) {
              <app-fin-head-picker [head]="head()" (headChange)="head.set($event)" [query]="t === 'ASSET' ? { headType: t, spendable: true } : { headType: t }" />
            }
          </pj-field>
          <pj-field label="Function"><select class="pj-input" name="function" [(ngModel)]="functionId">@for (f of functions(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select></pj-field>
        }
        <pj-field label="Estimate for the year (₹)"><input class="pj-input fin-amount" type="number" min="0" step="1" name="amount" [(ngModel)]="amount" /></pj-field>
        <pj-field label="Note" [optional]="true"><input class="pj-input" name="note" maxlength="300" [(ngModel)]="note" /></pj-field>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-budget-line" class="pj-btn pj-btn-main" [disabled]="busy()">Save</button>
        @if (line()) { <button type="button" class="pj-btn pj-btn-danger" [disabled]="busy()" (click)="remove()">Remove</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinBudgetLineComponent {
  readonly open = input(false);
  readonly budgetId = input('');
  readonly line = input<(FinBudgetLine & { fundName?: string }) | null>(null);
  readonly closed = output<void>();
  readonly saved = output<FinBudget>();

  private fin = inject(FinService);
  readonly funds = signal<FinCodeName[]>([]);
  readonly functions = signal<FinCodeName[]>([]);
  readonly head = signal<FinHead | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  fundId = '';
  functionId = '';
  type = 'EXPENSE';
  amount: number | null = null;
  note = '';

  constructor() {
    effect(() => {
      const open = this.open();
      const line = this.line();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        this.head.set(null);
        this.amount = line ? line.amount : null;
        this.note = line?.note || '';
        if (line) return;
        forkJoin({ funds: this.fin.funds(), functions: this.fin.functions() }).subscribe({
          next: (r) => {
            this.funds.set(r.funds);
            this.functions.set(r.functions);
            this.fundId ||= r.funds[0]?.id || '';
            this.functionId ||= r.functions[0]?.id || '';
          },
          error: (e) => this.problem.set(errorText(e)),
        });
      });
    });
  }

  save(): void {
    const l = this.line();
    if ((!l && !this.head()) || this.amount === null || this.amount < 0) {
      this.problem.set('Choose the account and give the estimate.');
      return;
    }
    this.send(this.fin.post<FinBudget>(`/budgets/${this.budgetId()}/lines`, {
      fundId: l?.fundId || this.fundId, accountHeadId: l?.accountHeadId || this.head()!.id, functionId: l?.functionId || this.functionId,
      amount: this.amount, note: this.note || null,
    }));
  }

  remove(): void {
    this.send(this.fin.remove<FinBudget>(`/budgets/${this.budgetId()}/lines/${this.line()!.id}`));
  }

  private send(request: Observable<FinBudget>): void {
    this.busy.set(true);
    this.problem.set('');
    request.subscribe({
      next: (b) => {
        this.busy.set(false);
        this.saved.emit(b);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
