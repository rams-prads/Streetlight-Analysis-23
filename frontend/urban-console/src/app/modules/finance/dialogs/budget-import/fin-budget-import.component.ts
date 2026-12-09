import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinBudget } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';

/** Department estimates from a spreadsheet: all rows are taken or none. */
@Component({
  selector: 'app-fin-budget-import',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Load estimates from a file" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-budget-import" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <p class="fin-note">The first line names the columns: <span class="pj-mono">fund,code,function,amount</span>. A line already estimated is replaced.</p>
        <pj-field label="File (CSV)" [optional]="true"><input class="pj-input" type="file" accept=".csv,text/csv" (change)="read($event)" /></pj-field>
        <pj-field label="Or paste the rows"><textarea class="pj-input pj-mono" name="csv" rows="10" [(ngModel)]="csv"></textarea></pj-field>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-budget-import" class="pj-btn pj-btn-main" [disabled]="busy()">Load</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinBudgetImportComponent {
  readonly open = input(false);
  readonly budgetId = input('');
  readonly closed = output<void>();
  readonly saved = output<FinBudget>();

  private fin = inject(FinService);
  readonly busy = signal(false);
  readonly problem = signal('');
  csv = '';

  constructor() {
    effect(() => {
      if (!this.open()) return;
      untracked(() => {
        this.csv = '';
        this.problem.set('');
      });
    });
  }

  read(event: Event): void {
    const file = (event.target as HTMLInputElement).files?.[0];
    file?.text().then((text) => (this.csv = text));
  }

  save(): void {
    if (this.csv.trim().length < 10) {
      this.problem.set('Choose a file or paste the rows.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<FinBudget>(`/budgets/${this.budgetId()}/import`, { csv: this.csv }).subscribe({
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
