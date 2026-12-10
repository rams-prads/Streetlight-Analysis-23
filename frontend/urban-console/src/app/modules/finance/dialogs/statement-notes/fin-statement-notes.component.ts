import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinReport } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';

/** The notes printed under the statements of one year. */
@Component({
  selector: 'app-fin-statement-notes',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="'Notes for ' + (report()?.yearCode || '')" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-notes" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <pj-field label="Notes to the accounts" hint="Accounting policies and anything a reader should know">
          <textarea class="pj-input" name="text" rows="14" maxlength="20000" [(ngModel)]="text"></textarea>
        </pj-field>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-notes" class="pj-btn pj-btn-main" [disabled]="busy()">Save the notes</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinStatementNotesComponent {
  readonly report = input<FinReport | null>(null);
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<void>();

  private fin = inject(FinService);
  readonly busy = signal(false);
  readonly problem = signal('');
  text = '';

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.text = this.report()?.notes || '';
        this.problem.set('');
      });
    });
  }

  save(): void {
    this.busy.set(true);
    this.problem.set('');
    this.fin.put('/statements/notes', { yearId: this.report()!.yearId, text: this.text }).subscribe({
      next: () => {
        this.busy.set(false);
        this.closed.emit();
        this.saved.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
