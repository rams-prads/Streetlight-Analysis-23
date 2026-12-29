import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlApplication } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { dateText, timeText } from '../../../../shared/format/pj-format';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { ConfirmationComponent } from '../../../../shared/ui';
import { Ask, AskDialogComponent } from '../../../../shared/register';
import { counterAsk } from '../../trl-steps';
import { errorText } from '../../trl-utils';

type Decision = 'APPROVE' | 'RETURN' | 'REJECT';

/**
 * The note sheet (TRL-T01): every note on the application in order, the way officers already keep a file's noting, and the
 * decision at its foot. Returning or rejecting needs a note, which the trader sees; approving can add conditions printed on
 * the licence. Every decision ends on a green confirmation that says what happens next.
 */
@Component({
  selector: 'app-trl-notes',
  standalone: true,
  imports: [FormsModule, IconComponent, AskDialogComponent, ConfirmationComponent],
  template: `
    @let a = app();
    <aside class="trl-notes" aria-labelledby="trl-notes-h">
      <header class="trl-notes-head">
        <h2 id="trl-notes-h" class="trl-h">Note sheet</h2>
        <p class="trl-note">{{ a.applicationNo }}, every note in order</p>
      </header>
      <ol class="trl-log">
        @for (n of a.notes; track n.id) {
          <li class="trl-log-note" [class]="'trl-log-note ' + n.kind.toLowerCase()">
            <small>{{ date(n.at) }}, {{ time(n.at) }}, {{ n.by }}</small>{{ n.text }}
          </li>
        } @empty {
          <li class="trl-muted">No notes yet.</li>
        }
      </ol>

      @if (outcome(); as o) {
        <pj-confirmation [heading]="o.heading" refLabel="Application" [reference]="a.applicationNo">
          <p>{{ o.text }}</p>
          @if (hasNext()) { <p><button type="button" class="pj-btn pj-btn-secondary" (click)="next.emit()">Open the next application</button></p> }
        </pj-confirmation>
      } @else if (canDecide() || canNote()) {
        <form class="trl-decide" (submit)="$event.preventDefault()" novalidate>
          <label class="pj-field-label" for="trl-note-text">{{ canDecide() ? 'Your note' : 'Add a note' }}</label>
          <textarea id="trl-note-text" class="pj-input" name="note" rows="3" maxlength="2000" [(ngModel)]="note"
            [placeholder]="canDecide() ? 'Needed to return or reject. The trader sees it.' : 'What you found, for the officer.'"></textarea>
          @if (canDecide()) {
            @if (conditions.length) {
              <fieldset class="trl-fieldset">
                <legend>Conditions printed on the licence</legend>
                @for (c of conditions; track $index; let i = $index) {
                  <div class="trl-inline">
                    <label class="pj-sr-only" [for]="'trl-cond-' + i">Condition {{ i + 1 }}</label>
                    <input class="pj-input trl-cond" [id]="'trl-cond-' + i" [name]="'cond' + i" maxlength="300" [(ngModel)]="conditions[i]" />
                    <button type="button" class="pj-btn pj-btn-tertiary pj-btn-icon" (click)="conditions.splice(i, 1)" [attr.aria-label]="'Remove condition ' + (i + 1)" title="Remove">
                      <app-icon name="ri-close-line" [size]="20"></app-icon></button>
                  </div>
                }
              </fieldset>
            }
            <button type="button" class="pj-btn pj-btn-tertiary trl-add-cond" (click)="conditions.push('')">Add a condition to the licence</button>
          }
          @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
          @if (canDecide()) {
            <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="decide('APPROVE')">Approve</button>
            <div class="trl-decide-row">
              <button type="button" class="pj-btn pj-btn-secondary" [disabled]="busy()" (click)="decide('RETURN')">Send back</button>
              <button type="button" class="pj-btn pj-btn-danger" [disabled]="busy()" (click)="decide('REJECT')">Reject</button>
            </div>
            @if (canNote()) { <button type="button" class="pj-btn pj-btn-tertiary" [disabled]="busy()" (click)="addNote()">Only add the note</button> }
          } @else {
            <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="addNote()">Add the note</button>
          }
        </form>
      }
      @if (toTake()) {
        <div class="trl-decide">
          <p class="trl-note">The fee is still to be paid. The trader can pay it here instead of online.</p>
          <button type="button" class="pj-btn" [class.pj-btn-main]="!outcome()" [class.pj-btn-secondary]="!!outcome()" (click)="take()">Take the fee at the counter</button>
        </div>
      }
    </aside>
    @if (asking(); as x) { <pj-ask [ask]="x" [api]="trl.forms" (closed)="taken($event)" /> }
  `,
})
export class TrlNotesComponent {
  readonly app = input.required<TrlApplication>();
  readonly permissions = input<string[]>([]);
  readonly hasNext = input(false);
  readonly changed = output<TrlApplication>();
  readonly next = output<void>();
  readonly trl = inject(TrlService);
  readonly asking = signal<Ask | null>(null);
  readonly date = dateText;
  readonly time = timeText;

  note = '';
  conditions: string[] = [];
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly outcome = signal<{ heading: string; text: string } | null>(null);

  readonly open = computed(() => ['WITH_DESK', 'RETURNED'].includes(this.app().status));
  readonly canDecide = computed(() => this.app().status === 'WITH_DESK' && this.permissions().includes('applications.decide'));
  readonly canNote = computed(() => this.open() && this.permissions().includes('applications.note'));

  /** What the counter may take: the whole fee with its GST, once approved. */
  readonly toTake = computed(() => (this.app().status === 'PAYMENT_DUE' && this.permissions().includes('counter.collect') ? this.app().toPay || 0 : 0));

  take(): void {
    const a = this.app();
    this.asking.set(counterAsk('Take the fee', `/applications/${encodeURIComponent(a.applicationNo)}/pay-at-counter`, this.toTake(), `${a.title}, for ${a.who}. The licence is issued at once.`));
  }

  taken(r: { text: string; answer: { application: TrlApplication } } | null): void {
    this.asking.set(null);
    if (!r) return;
    this.outcome.set({ heading: 'Fee taken', text: r.text });
    this.changed.emit(r.answer.application);
  }

  constructor() {
    // a different application clears the form and any earlier outcome
    let shown = '';
    effect(() => {
      const no = this.app().applicationNo;
      untracked(() => {
        if (no === shown) return;
        shown = no;
        this.note = '';
        this.conditions = [];
        this.problem.set('');
        this.outcome.set(null);
      });
    });
  }

  decide(decision: Decision): void {
    const note = this.note.trim();
    if (decision !== 'APPROVE' && note.length < 10) {
      this.problem.set('Write a note of at least 10 characters saying why. The trader sees it.');
      return;
    }
    const conditions = decision === 'APPROVE' ? this.conditions.map((c) => c.trim()).filter(Boolean) : [];
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<{ message: string; application: TrlApplication }>(`/applications/${encodeURIComponent(this.app().applicationNo)}/decide`,
      { decision, note: note || null, conditions }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.outcome.set({ heading: { APPROVE: 'Approved', RETURN: 'Sent back', REJECT: 'Rejected' }[decision], text: r.message });
        this.changed.emit(r.application);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  addNote(): void {
    const text = this.note.trim();
    if (text.length < 3) {
      this.problem.set('Write the note first.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.trl.post<TrlApplication>(`/applications/${encodeURIComponent(this.app().applicationNo)}/notes`, { text }).subscribe({
      next: (a) => {
        this.busy.set(false);
        this.note = '';
        this.changed.emit(a);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
