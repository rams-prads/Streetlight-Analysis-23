import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinBudget } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText, todayIso } from '../../fin-utils';

export type FinStep = 'committee' | 'council' | 'send-back';

const HEADINGS: Record<FinStep, string> = { committee: 'Standing Committee approval', council: 'Council approval', 'send-back': 'Send the estimates back' };

/** Records the Standing Committee's or the Council's resolution on the estimates, or sends them back. */
@Component({
  selector: 'app-fin-resolution',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="headings[step()]" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-resolution" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        @if (step() === 'send-back') {
          <pj-field label="What needs changing"><input class="pj-input" name="reason" maxlength="500" [(ngModel)]="reason" /></pj-field>
        } @else {
          <pj-field label="Resolution number"><input class="pj-input" name="reference" maxlength="80" [(ngModel)]="reference" /></pj-field>
          <pj-field label="Date of the resolution"><input class="pj-input" type="date" name="date" [max]="today" [(ngModel)]="date" /></pj-field>
          @if (step() === 'council') { <p class="fin-note">The estimates come into force and every order and bill is checked against them.</p> }
        }
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-resolution" class="pj-btn pj-btn-main" [disabled]="busy()">{{ step() === 'send-back' ? 'Send back' : 'Record approval' }}</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinResolutionComponent {
  readonly open = input(false);
  readonly step = input<FinStep>('committee');
  readonly budgetId = input('');
  readonly closed = output<void>();
  readonly saved = output<FinBudget>();

  private fin = inject(FinService);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly today = todayIso();
  readonly headings = HEADINGS;
  reference = '';
  date = todayIso();
  reason = '';

  constructor() {
    effect(() => {
      if (!this.open()) return;
      untracked(() => {
        this.reference = this.reason = '';
        this.date = todayIso();
        this.problem.set('');
      });
    });
  }

  save(): void {
    const back = this.step() === 'send-back';
    if (back ? this.reason.trim().length < 5 : this.reference.trim().length < 2 || !this.date) {
      this.problem.set(back ? 'Say what needs changing.' : 'Give the resolution number and its date.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<FinBudget>(`/budgets/${this.budgetId()}/${this.step()}`, back ? { reason: this.reason } : { reference: this.reference, date: this.date }).subscribe({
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
