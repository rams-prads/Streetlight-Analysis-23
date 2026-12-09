import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FinAheadSetup } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { SidePanelComponent, SkeletonComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';

/** Settings for the home graph: which funds hold money free to use, the balance to warn below, and when approved payments go. */
@Component({
  selector: 'app-fin-ahead-setup',
  standalone: true,
  imports: [SidePanelComponent, SkeletonComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Settings for the home graph" (closed)="closed.emit()">
      <div class="fin-panel">
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        @if (setup(); as s) {
          <fieldset class="fin-choices">
            <legend>Funds whose money is free to use</legend>
            @for (f of s.funds; track f.id) {
              <label class="fin-check"><input type="checkbox" [checked]="free().includes(f.id)" (change)="pick(f.id, $any($event.target).checked)" /> {{ f.name }} <span class="pj-mono">{{ f.code }}</span></label>
            }
          </fieldset>
          <p class="fin-note">Money in a grant’s bank account and a bond’s ring-fenced accounts is never counted as free.</p>
          <label class="pj-field-label" for="fa-line">Warn below this balance (₹)</label>
          <input id="fa-line" class="pj-input" inputmode="decimal" [value]="line()" (input)="line.set($any($event.target).value)" placeholder="One month of usual costs" />
          <p class="fin-note">Leave it empty to warn below one month of the usual monthly costs.</p>
          <label class="pj-field-label" for="fa-days">Days after approval a payment without a due date is expected to go</label>
          <input id="fa-days" class="pj-input" type="number" min="1" max="60" [value]="days()" (input)="days.set($any($event.target).value)" />
        } @else if (!problem()) { <pj-skeleton shape="block" height="10rem" /> }
      </div>
      <div pjPanelFoot class="fin-foot">
        <button type="button" class="pj-btn pj-btn-main" [disabled]="busy() || !setup()" (click)="save()">Save</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinAheadSetupComponent {
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<void>();

  private fin = inject(FinService);
  readonly setup = signal<FinAheadSetup | null>(null);
  readonly free = signal<string[]>([]);
  readonly line = signal('');
  readonly days = signal('7');
  readonly busy = signal(false);
  readonly problem = signal('');

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.setup.set(null);
        this.problem.set('');
        this.fin.get<FinAheadSetup>('/ahead/setup').subscribe({
          next: (s) => {
            this.setup.set(s);
            this.free.set([...s.freeFundIds]);
            this.line.set(s.safetyLine === null ? '' : String(s.safetyLine));
            this.days.set(String(s.payWithinDays));
          },
          error: (e) => this.problem.set(errorText(e)),
        });
      });
    });
  }

  pick(id: string, on: boolean): void {
    this.free.update((f) => (on ? [...f, id] : f.filter((x) => x !== id)));
  }

  save(): void {
    const raw = this.line().replace(/[,\s₹]/g, '');
    const line = raw ? Number(raw) : null;
    const days = Number(this.days());
    if (line !== null && !(line >= 0)) return this.problem.set('Enter the balance in rupees, or leave it empty.');
    if (!(days >= 1 && days <= 60)) return this.problem.set('Enter between 1 and 60 days.');
    this.busy.set(true);
    this.problem.set('');
    this.fin.put('/ahead/setup', { freeFundIds: this.free(), safetyLine: line, payWithinDays: days }).subscribe({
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
