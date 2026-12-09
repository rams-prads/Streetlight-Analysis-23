import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinYearView } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';

export type YearStep = 'ask' | 'approve' | 'reject' | 'reopen';

const WORDS: Record<YearStep, { heading: string; field: string; button: string; needed: boolean; done: string }> = {
  ask: { heading: 'Ask for the year-end close', field: 'Note for the approver', button: 'Send for approval', needed: false, done: 'Sent for approval' },
  approve: { heading: 'Approve the year-end close', field: 'Remark', button: 'Close the year', needed: false, done: 'Year closed' },
  reject: { heading: 'Send the close back', field: 'Why it goes back', button: 'Send it back', needed: true, done: 'Sent back' },
  reopen: { heading: 'Reopen the year', field: 'Why it is being reopened', button: 'Reopen the year', needed: true, done: 'Year reopened' },
};

/** One step of the year-end close: asking, approving, sending back or reopening, with what it will do spelled out. */
@Component({
  selector: 'app-fin-year-decision',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, ConfirmationComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="words().heading" (closed)="closed.emit()">
      @if (done()) {
        <pj-confirmation [heading]="words().done" refLabel="Financial year" [reference]="year()?.code || ''"><p>{{ after() }}</p></pj-confirmation>
      } @else {
        <form class="pj-form-stack" id="fin-year-step" (submit)="$event.preventDefault(); act()" novalidate>
          @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
          <p>{{ effectText() }}</p>
          @if (step() === 'ask' || step() === 'approve') {
            <ul class="fin-panel-lines">
              @for (f of year()?.figures || []; track f.fundId) {
                <li><div><b>{{ f.fundName }}</b><span class="fin-note">{{ f.surplus < 0 ? 'Deficit' : 'Surplus' }} moved to the municipal fund</span></div>
                  <div class="fin-panel-amount">{{ money(f.surplus < 0 ? -f.surplus : f.surplus) }}</div></li>
              } @empty { <li><div>No income or expenditure to move.</div></li> }
            </ul>
          }
          <pj-field [label]="words().field" [optional]="!words().needed"><input class="pj-input" name="note" maxlength="500" [(ngModel)]="note" /></pj-field>
        </form>
      }
      <div pjPanelFoot class="fin-foot">
        @if (!done()) { <button type="submit" form="fin-year-step" class="pj-btn pj-btn-main" [disabled]="busy()">{{ words().button }}</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinYearDecisionComponent {
  readonly year = input<FinYearView | null>(null);
  readonly step = input<YearStep>('ask');
  readonly open = input(false);
  readonly closed = output<void>();
  readonly changed = output<void>();

  private fin = inject(FinService);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly done = signal(false);
  note = '';
  money = moneyExact;

  readonly words = computed(() => WORDS[this.step()]);
  readonly effectText = computed(() => {
    const y = this.year();
    if (!y) return '';
    if (this.step() === 'reject') return 'Nothing in the books changes. It can be asked for again.';
    if (this.step() === 'reopen') return 'The closing entries are reversed, March opens again and the carried orders come back to this year.';
    return `Each fund’s income and expenditure move into its municipal fund balance, March is closed, and ${y.openOrders} open ${y.openOrders === 1 ? 'order moves' : 'orders move'} to the next year.`;
  });
  readonly after = computed(() => ({
    ask: 'Someone else approves it before anything changes.',
    approve: 'Balances carry into the next year by themselves.',
    reject: 'The person who asked can see your reason.',
    reopen: 'Corrections can be entered, then the year closed again.',
  })[this.step()]);

  constructor() {
    effect(() => {
      const open = this.open();
      this.step();
      untracked(() => {
        if (!open) return;
        this.note = '';
        this.done.set(false);
        this.problem.set('');
      });
    });
  }

  act(): void {
    const y = this.year();
    if (!y) return;
    if (this.words().needed && this.note.trim().length < 5) {
      this.problem.set('Say why.');
      return;
    }
    const step = this.step();
    const path = step === 'ask' ? `/closing/years/${y.id}/close` : `/closing/year-closes/${y.close!.id}/${step}`;
    const body = step === 'ask' ? { note: this.note || null } : step === 'approve' ? { remark: this.note || null } : { reason: this.note };
    this.busy.set(true);
    this.problem.set('');
    this.fin.post(path, body).subscribe({
      next: () => {
        this.busy.set(false);
        this.done.set(true);
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
