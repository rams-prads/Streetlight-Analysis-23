import { Component, computed, inject, input } from '@angular/core';
import { moneyExact, moneyShort } from '../../../../shared/format/pj-format';
import { AheadEvent, AheadPlan, dayShort } from '../../ahead/ahead-plan';

/**
 * One month (or week) of the home graph, beside it: everything expected to go out and come in. Untick one to leave it out,
 * or move a payment that has no fixed date to the month before or after, and watch the line. Nothing is recorded.
 */
@Component({
  selector: 'app-fin-ahead-month',
  standalone: true,
  template: `
    @for (part of parts(); track part.title) {
      @if (part.rows.length) {
        <section class="fa-psec fa-list">
          <h3>{{ part.title }}<span>{{ short(part.total) }}</span></h3>
          <ul>
            @for (e of part.rows; track e.id) {
              <li [class.fa-off]="plan.off().has(e.id)" [class.fa-hot]="plan.hot() === e.id" [attr.data-event]="e.id">
                <label>
                  <input type="checkbox" [checked]="!plan.off().has(e.id)" (change)="plan.setCounted(e.id, $any($event.target).checked)"
                    [attr.aria-label]="'Count ' + e.what + ' on ' + day(e.date)" />
                  <span><b>{{ e.what }}</b><small>{{ note(e) }}</small></span>
                </label>
                <em [class.fa-in]="e.amount > 0">{{ e.amount > 0 ? '+ ' : '' }}{{ exact(e.amount) }}</em>
                @if (plan.canMove(e, -1) || plan.canMove(e, 1)) {
                  <span class="fa-moves">
                    @if (plan.canMove(e, -1)) { <button type="button" class="pj-btn pj-btn-secondary fa-btn-sm" (click)="plan.move(e, -1)" [attr.aria-label]="'Move ' + e.what + ' a month earlier'">A month earlier</button> }
                    @if (plan.canMove(e, 1)) { <button type="button" class="pj-btn pj-btn-secondary fa-btn-sm" (click)="plan.move(e, 1)" [attr.aria-label]="'Move ' + e.what + ' a month later'">A month later</button> }
                  </span>
                }
              </li>
            }
          </ul>
        </section>
      }
    } @empty {}
    @if (!rows().length) { <p class="fa-note">Nothing is expected in this period.</p> }
    @if (plan.changed()) { <div class="fa-panel-acts"><button type="button" class="pj-btn pj-btn-secondary" (click)="plan.reset()">Undo all changes</button></div> }
  `,
})
export class FinAheadMonthComponent {
  readonly index = input.required<number>();
  readonly plan = inject(AheadPlan);

  readonly rows = computed(() => {
    const p = this.plan.periods()[this.index()];
    return p ? this.plan.listFor(p) : [];
  });

  readonly parts = computed(() => {
    const counted = (xs: AheadEvent[]) => xs.filter((e) => !this.plan.off().has(e.id)).reduce((s, e) => s + Math.abs(this.plan.effectOf(e)), 0);
    const out = this.rows().filter((e) => e.amount < 0), inn = this.rows().filter((e) => e.amount > 0);
    return [{ title: 'Money out', rows: out, total: counted(out) }, { title: 'Money in', rows: inn, total: counted(inn) }];
  });

  note(e: AheadEvent): string {
    const parts = [dayShort(e.date), e.who];
    if (e.on !== e.date) parts.push(`moved from ${dayShort(e.on)}`);
    if (e.group === 'waiting') parts.push('not yet approved');
    if (this.plan.view() === 'free' && e.tied) parts.push('tied money, not counted here');
    return parts.filter(Boolean).join(' · ');
  }

  short(n: number): string {
    return moneyShort(n);
  }

  exact(n: number): string {
    return moneyExact(Math.abs(n));
  }

  day(iso: string): string {
    return dayShort(iso);
  }
}
