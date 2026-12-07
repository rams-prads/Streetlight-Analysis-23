import { Component, computed, inject, input, output } from '@angular/core';
import { moneyShort } from '../../../shared/format/pj-format';
import { AheadPlan, DAY, dayShort, isoOf } from './ahead-plan';

/**
 * The columns under the graph: what came in and went out so far, then for each month (or week) ahead what comes in, what
 * goes out, what it ends with, and its two largest items. On a wide page each column sits under its part of the graph.
 * Choosing a column, or anything in it, opens that period beside the graph.
 */
@Component({
  selector: 'app-fin-month-columns',
  standalone: true,
  host: { class: 'fa-cols-wrap' },
  template: `
    <div class="fa-cols" [style.--fa-cols]="template()" [style.--fa-n]="columns().length - 1">
      @for (c of columns(); track c.period.label) {
        @if (c.period.past) {
          <section class="fa-col fa-col-past" [attr.aria-label]="c.period.long">
            <h3>{{ c.period.label }}{{ plan.view() === 'free' ? ', all money' : '' }}</h3>
            <p><span>Came in</span><b class="fa-in">{{ short(c.cameIn) }}</b></p>
            <p><span>Went out</span><b>{{ short(c.wentOut) }}</b></p>
            <p class="fa-end"><span>{{ plan.view() === 'free' ? 'Free today' : 'Held today' }}</span><b>{{ short(c.ends) }}</b></p>
          </section>
        } @else {
          <section class="fa-col" [class.fa-low]="!!c.dip" [class.fa-picked]="picked() === c.index" (click)="open.emit({ index: c.index, id: null })">
            <h3><button type="button" class="fa-col-head" (click)="$event.stopPropagation(); open.emit({ index: c.index, id: null })"
              [attr.aria-label]="'Open ' + c.period.long">{{ c.period.label }}</button></h3>
            <p><span>In</span><b class="fa-in">{{ c.cameIn ? '+ ' + short(c.cameIn) : '0' }}</b></p>
            <p><span>Out</span><b>{{ c.wentOut ? '− ' + short(c.wentOut) : '0' }}</b></p>
            <p class="fa-end"><span>Ends</span><b>{{ short(c.ends) }}</b></p>
            @if (c.dip) { <p class="fa-dip">Dips to {{ short(c.dip[1]) }} on {{ day(c.dip[0]) }}</p> }
            @for (e of c.top; track e.id) {
              <button type="button" class="fa-chip" [class.fa-chip-in]="e.amount > 0" [attr.title]="e.what"
                (click)="$event.stopPropagation(); open.emit({ index: c.index, id: e.id })">
                <span>{{ e.short }}</span><b>{{ short(e.amount) }}</b>
              </button>
            }
            @if (c.more) {
              <button type="button" class="fa-more" (click)="$event.stopPropagation(); open.emit({ index: c.index, id: null })">{{ c.more }} more</button>
            }
          </section>
        }
      }
    </div>
  `,
})
export class FinMonthColumnsComponent {
  /** The column whose panel is open. */
  readonly picked = input<number | null>(null);
  readonly open = output<{ index: number; id: string | null }>();

  readonly plan = inject(AheadPlan);
  readonly columns = this.plan.columns;

  /** Each column as wide as the time it covers, so it sits under its part of the graph. */
  readonly template = computed(() => {
    const cols = this.columns();
    const total = cols.reduce((s, c) => s + c.period.to - c.period.from + DAY, 0) || 1;
    return cols.map((c) => `minmax(0, ${((c.period.to - c.period.from + DAY) / total).toFixed(4)}fr)`).join(' ');
  });

  short(n: number): string {
    return moneyShort(Math.abs(n));
  }

  day(t: number): string {
    return dayShort(isoOf(t));
  }
}
