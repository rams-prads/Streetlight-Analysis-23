import { Component, computed, inject, output, signal } from '@angular/core';
import { FinAheadGroup } from '../../../../core/models/fin.model';
import { moneyExact, moneyShort } from '../../../../shared/format/pj-format';
import { AheadPlan, GROUP_NAME, GROUP_WHY, dayShort } from '../../ahead/ahead-plan';

/**
 * "Try a change", beside the home graph: which money to show, what to count, a new cost to try, and where to warn. The graph
 * follows each change at once. Nothing is recorded.
 */
@Component({
  selector: 'app-fin-ahead-change',
  standalone: true,
  template: `
    <section class="fa-psec">
      <h3>Which money</h3>
      <div class="fa-seg" role="group" aria-label="Which money">
        <button type="button" [attr.aria-pressed]="plan.view() === 'all'" (click)="plan.view.set('all')">All money</button>
        <button type="button" [attr.aria-pressed]="plan.view() === 'free'" [disabled]="!ready()" (click)="plan.view.set('free')">Free to use</button>
      </div>
      @if (!ready()) {
        <p class="fa-note">Which funds hold money free to use has not been chosen yet.
          @if (canSetUp()) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="setup.emit()">Choose them</button> }
        </p>
      } @else if (plan.view() === 'free') {
        <p class="fa-note">{{ short(tied()) }} held in grant, bond and other tied accounts is left out.</p>
      }
    </section>

    <section class="fa-psec">
      <h3>What to count</h3>
      @for (g of groups(); track g) {
        <button type="button" class="fa-switch" role="switch" [attr.aria-checked]="plan.on()[g]" (click)="plan.setGroup(g, !plan.on()[g])">
          <i aria-hidden="true"></i>
          <span><b>{{ name[g] }}</b><small>{{ why[g] }}</small></span>
          <em>{{ total(g) }}</em>
        </button>
      }
    </section>

    <section class="fa-psec">
      <h3>Can we afford something new?</h3>
      <form class="fa-try" (submit)="$event.preventDefault(); add()">
        <label class="fa-field fa-wide">What<input [value]="what()" (input)="what.set($any($event.target).value)" placeholder="Road resurfacing, ward 14" autocomplete="off" maxlength="80" /></label>
        <label class="fa-field">Amount (₹)<input [value]="amount()" (input)="amount.set($any($event.target).value)" inputmode="decimal" /></label>
        <label class="fa-field">Paid on<input type="date" [value]="on()" (input)="on.set($any($event.target).value)" [min]="plan.tomorrow()" [max]="plan.lastDay()" /></label>
        <button type="submit" class="pj-btn pj-btn-main">Add to the graph</button>
      </form>
      @if (problem()) { <p class="fa-problem" role="alert">{{ problem() }}</p> }
      @for (t of plan.trials(); track t.id) {
        <p class="fa-trial"><span>{{ t.what }}, {{ day(t.date) }}</span><b>{{ exact(-t.amount) }}</b>
          <button type="button" class="pj-btn pj-btn-secondary fa-btn-sm" (click)="plan.removeTrial(t.id)">Remove</button></p>
      }
    </section>

    <section class="fa-psec fa-row">
      <label class="fa-field fa-inline">Warn me below
        <select [value]="plan.floor()" (change)="plan.floor.set(+$any($event.target).value)">
          @for (o of floors(); track o) { <option [value]="o" [selected]="o === plan.floor()">{{ o ? short(o) : 'No warning' }}</option> }
        </select>
      </label>
      <button type="button" class="fa-toggle" [attr.aria-pressed]="plan.closer()" (click)="plan.closer.set(!plan.closer())">Closer look at the graph</button>
    </section>

    <p class="fa-note">The dashed line is a plan: approved payments go on their due date or within {{ plan.data()?.payWithinDays }} days,
      usual costs repeat at their middle amount, and collections are an average month.</p>
    <div class="fa-panel-acts">
      @if (plan.changed()) { <button type="button" class="pj-btn pj-btn-secondary" (click)="plan.reset()">Undo all changes</button> }
      @if (canSetUp()) { <button type="button" class="pj-btn pj-btn-tertiary" (click)="setup.emit()">Settings for this page</button> }
    </div>
  `,
})
export class FinAheadChangeComponent {
  readonly setup = output<void>();
  readonly plan = inject(AheadPlan);
  readonly name = GROUP_NAME;
  readonly why = GROUP_WHY;
  readonly what = signal('');
  readonly amount = signal('');
  readonly on = signal('');
  readonly problem = signal('');

  readonly ready = computed(() => !!this.plan.data()?.freeReady);
  readonly canSetUp = computed(() => !!this.plan.data()?.canSetUp);
  readonly tied = computed(() => this.plan.data()?.tiedToday ?? 0);
  readonly groups = computed<FinAheadGroup[]>(() => ['due', 'waiting', 'usual', 'income', ...(this.plan.trials().length ? ['trial' as const] : [])]);

  /** Half, the same, and two, four and eight times the city's level, rounded to lakhs, and none. */
  readonly floors = computed(() => {
    const base = this.plan.data()?.safetyLine || 1000000;
    const set = new Set([0, ...[0.5, 1, 2, 4, 8].map((m) => Math.max(Math.round((base * m) / 100000) * 100000, 100000)), this.plan.floor()]);
    return [...set].sort((a, b) => a - b);
  });

  total(g: FinAheadGroup): string {
    const n = this.plan.groupTotal(g);
    return `${n > 0 ? '+ ' : n < 0 ? '− ' : ''}${moneyShort(Math.abs(n))}`;
  }

  add(): void {
    const date = this.on() || this.defaultDate();
    const wrong = this.plan.addTrial(this.what(), this.amount(), date);
    this.problem.set(wrong);
    if (!wrong) {
      this.what.set('');
      this.amount.set('');
    }
  }

  private defaultDate(): string {
    return this.plan.span()?.to ?? this.plan.lastDay();
  }

  short(n: number): string {
    return moneyShort(n);
  }

  exact(n: number): string {
    return moneyExact(n);
  }

  day(iso: string): string {
    return dayShort(iso);
  }
}
