import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinCloseSetup, FinHead } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';

/** The city's closing rules: whether reconciliation must come first, the cut-off for late bills, and where provisions sit. */
@Component({
  selector: 'app-fin-close-rules',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, FinHeadPickerComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Closing rules" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-rules" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <pj-field label="Bank reconciliation before a close">
          <select class="pj-input" name="require" [(ngModel)]="require">
            <option [ngValue]="false">Warn if it is missing</option>
            <option [ngValue]="true">Must be approved first</option>
          </select>
        </pj-field>
        <pj-field label="Last day for bills of the year just ended" hint="Month and day, as 04-30">
          <input class="pj-input" name="cutoff" maxlength="5" [(ngModel)]="cutoff" autocomplete="off" /></pj-field>
        <pj-field label="Account that holds provisions"><app-fin-head-picker [head]="head()" (headChange)="head.set($event)" [query]="{ headType: 'LIABILITY' }" /></pj-field>
        <pj-field label="Why it is changed"><input class="pj-input" name="reason" maxlength="500" [(ngModel)]="reason" /></pj-field>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-rules" class="pj-btn pj-btn-main" [disabled]="busy()">Save</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinCloseRulesComponent {
  readonly setup = input<FinCloseSetup | null>(null);
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<void>();

  private fin = inject(FinService);
  readonly head = signal<FinHead | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  require = false;
  cutoff = '';
  reason = '';

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        const s = this.setup();
        if (!open || !s) return;
        this.require = s.requireReconciliation;
        this.cutoff = s.billCutoff;
        this.head.set(s.provisionHead as FinHead | null);
        this.reason = '';
        this.problem.set('');
      });
    });
  }

  save(): void {
    if (!/^\d\d-\d\d$/.test(this.cutoff) || this.reason.trim().length < 5) {
      this.problem.set('Give the cut-off as month-day, and say why it is changed.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.put('/closing/setup', { requireReconciliation: this.require, billCutoff: this.cutoff, provisionHeadId: this.head()?.id || null, reason: this.reason }).subscribe({
      next: () => {
        this.busy.set(false);
        this.saved.emit();
        this.closed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
