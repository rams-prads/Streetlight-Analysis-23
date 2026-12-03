import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText, todayIso } from '../../fin-utils';

/** Opens a financial year (April to March) with its twelve months. */
@Component({
  selector: 'app-fin-year-form',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Open a financial year" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-year-form" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <pj-field label="Starting in April of" [hint]="'Opens the year ' + label()">
          <input class="pj-input short" type="number" name="startYear" min="2000" max="2100" [(ngModel)]="startYear" />
        </pj-field>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-year-form" class="pj-btn pj-btn-main" [disabled]="busy()">Open the year</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinYearFormComponent {
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<string>();

  private fin = inject(FinService);
  readonly busy = signal(false);
  readonly problem = signal('');
  startYear = 0;

  constructor() {
    effect(() => {
      if (!this.open()) return;
      untracked(() => {
        const [y, m] = todayIso().split('-').map(Number);
        this.startYear = m >= 4 ? y + 1 : y;
        this.problem.set('');
      });
    });
  }

  label(): string {
    return this.startYear ? `${this.startYear}–${String(this.startYear + 1).slice(-2)}` : '';
  }

  save(): void {
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<{ code: string }>('/years', { startYear: this.startYear }).subscribe({
      next: (y) => {
        this.busy.set(false);
        this.saved.emit(y.code);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
