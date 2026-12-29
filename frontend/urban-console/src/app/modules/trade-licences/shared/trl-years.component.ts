import { Component, input, model } from '@angular/core';
import { dateText } from '../../../shared/format/pj-format';
import { rupees } from './trl-total.component';

/** How many licence years to pay for together, each with its total and the day it runs to. Nothing shows when only one can be. */
@Component({
  selector: 'app-trl-years',
  standalone: true,
  template: `
    @if (choices().length > 1) {
      <fieldset class="trl-fieldset">
        <legend>How many years to pay for</legend>
        <div class="trl-choices trl-years">
          @for (c of choices(); track c.years) {
            <button type="button" class="trl-choice-card" [attr.aria-pressed]="value() === c.years" (click)="value.set(c.years)">
              <b>{{ c.years }} {{ c.years === 1 ? 'year' : 'years' }}, {{ money(c.total) }}</b><small>To {{ date(c.validTo) }}</small></button>
          }
        </div>
      </fieldset>
    }
  `,
})
export class TrlYearsComponent {
  readonly choices = input<{ years: number; total: number; validTo: string }[]>([]);
  readonly value = model(1);
  readonly money = rupees;
  readonly date = dateText;
}
