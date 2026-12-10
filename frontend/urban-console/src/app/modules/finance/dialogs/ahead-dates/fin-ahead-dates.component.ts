import { Component, input, output } from '@angular/core';
import { FinAheadDate } from '../../../../core/models/fin.model';
import { moneyShort } from '../../../../shared/format/pj-format';

/** What is late, then what falls due in the coming weeks, beside the home graph. Each opens the screen where it is done. */
@Component({
  selector: 'app-fin-ahead-dates',
  standalone: true,
  template: `
    @if (dates().length) {
      <ol class="fa-dates">
        @for (d of dates(); track $index) {
          <li [class.fa-late]="d.late">
            <button type="button" (click)="navigate.emit(d.section)">
              <time [attr.datetime]="d.date"><b>{{ +d.date.slice(8, 10) }}</b>{{ month(d.date) }}</time>
              <span><b>{{ d.what }}{{ d.amount ? ' ' + short(d.amount) : '' }}</b><small>{{ d.late ? 'Late. ' : '' }}{{ d.who }}</small></span>
            </button>
          </li>
        }
      </ol>
    } @else {
      <p class="fa-note">Nothing is late, and nothing falls due in the next two months.</p>
    }
  `,
})
export class FinAheadDatesComponent {
  readonly dates = input.required<FinAheadDate[]>();
  readonly navigate = output<string>();

  month(iso: string): string {
    return ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][+iso.slice(5, 7) - 1];
  }

  short(n: number): string {
    return moneyShort(n);
  }
}
