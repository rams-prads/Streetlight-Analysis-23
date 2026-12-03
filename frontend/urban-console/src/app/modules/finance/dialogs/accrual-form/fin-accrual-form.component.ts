import { Component, OnInit, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinCodeName, FinHead } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';

/** The last day of the month before today, which is the latest date an accrual can carry. */
function lastMonthEnd(): string {
  const now = new Date();
  const end = new Date(now.getFullYear(), now.getMonth(), 0);
  return `${end.getFullYear()}-${String(end.getMonth() + 1).padStart(2, '0')}-${String(end.getDate()).padStart(2, '0')}`;
}

/** A month-end entry that undoes itself on the first day of the next month: an expense not yet billed, or one paid early. */
@Component({
  selector: 'app-fin-accrual-form',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, FinHeadPickerComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Record an accrual" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-accrual" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <pj-field label="Kind">
          <select class="pj-input" name="kind" [(ngModel)]="kind">
            <option value="OWED">Expense of the month, not yet billed</option>
            <option value="EARLY">Paid now, belongs to a later month</option>
          </select>
        </pj-field>
        <pj-field label="Dated" hint="In a month that has ended"><input class="pj-input" type="date" name="date" [max]="latest" [(ngModel)]="date" /></pj-field>
        <pj-field label="Fund">
          <select class="pj-input" name="fund" [(ngModel)]="fundId">@for (f of funds(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select>
        </pj-field>
        <pj-field label="Function">
          <select class="pj-input" name="function" [(ngModel)]="functionId">@for (f of functions(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select>
        </pj-field>
        <pj-field label="Expense account"><app-fin-head-picker [head]="expense()" (headChange)="expense.set($event)" [query]="{ headType: 'EXPENSE' }" /></pj-field>
        <pj-field [label]="kind === 'OWED' ? 'Held as owed in' : 'Held as paid in advance in'">
          <app-fin-head-picker [head]="other()" (headChange)="other.set($event)" [query]="{ headType: kind === 'OWED' ? 'LIABILITY' : 'ASSET' }" />
        </pj-field>
        <pj-field label="Amount (₹)"><input class="pj-input fin-amount" type="number" min="0" step="0.01" name="amount" [(ngModel)]="amount" /></pj-field>
        <pj-field label="What it is for"><input class="pj-input" name="narration" maxlength="1000" [(ngModel)]="narration" autocomplete="off" /></pj-field>
        <p class="fin-note">Once approved, the opposite entry posts on the first day of the next month by itself.</p>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-accrual" class="pj-btn pj-btn-main" [disabled]="busy()">Send for approval</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinAccrualFormComponent implements OnInit {
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<string>();

  private fin = inject(FinService);
  readonly funds = signal<FinCodeName[]>([]);
  readonly functions = signal<FinCodeName[]>([]);
  readonly expense = signal<FinHead | null>(null);
  readonly other = signal<FinHead | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly latest = lastMonthEnd();
  kind: 'OWED' | 'EARLY' = 'OWED';
  date = lastMonthEnd();
  fundId = '';
  functionId = '';
  amount: number | null = null;
  narration = '';

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.expense.set(null);
        this.other.set(null);
        this.amount = null;
        this.narration = '';
        this.date = this.latest;
        this.problem.set('');
      });
    });
  }

  ngOnInit(): void {
    this.fin.funds().subscribe({ next: (f) => { this.funds.set(f); this.fundId = this.fundId || f[0]?.id || ''; } });
    this.fin.functions().subscribe({ next: (f) => { this.functions.set(f); this.functionId = this.functionId || f[0]?.id || ''; } });
  }

  save(): void {
    if (!this.expense() || !this.other() || !this.amount || this.amount <= 0 || this.narration.trim().length < 5) {
      this.problem.set('Give both accounts, an amount and what it is for.');
      return;
    }
    const line = (head: FinHead, debit: boolean) => ({ accountHeadId: head.id, functionId: this.functionId, debit: debit ? this.amount : 0, credit: debit ? 0 : this.amount });
    const owed = this.kind === 'OWED';
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<{ number: string }>('/closing/accruals', {
      voucherDate: this.date, fundId: this.fundId, narration: this.narration,
      lines: [line(owed ? this.expense()! : this.other()!, true), line(owed ? this.other()! : this.expense()!, false)],
    }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.saved.emit(r.number);
        this.closed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
