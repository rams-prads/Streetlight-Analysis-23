import { Component, input } from '@angular/core';

/**
 * Figure (spec section 5): a label, a value (a short amount or a whole number) and one context line. At most three in a
 * row (wrap them in <div class="pj-figures">), and none without a reason to act on it. A short amount ("₹2.7 L") gives the
 * exact one through `exact`, which screen readers read and the tooltip shows.
 *
 *   <pj-figure label="Still to collect" [value]="due | pjMoney:'short'" [exact]="due | pjMoney:'exact'"
 *     context="From 412 properties" />
 */
@Component({
  selector: 'pj-figure',
  standalone: true,
  host: { class: 'pj-figure' },
  template: `
    <span class="pj-figure-label">{{ label() }}</span>
    @if (exact() && exact() !== value()) {
      <span class="pj-figure-value" [title]="exact()"><span aria-hidden="true">{{ value() }}</span><span class="pj-sr-only">{{ exact() }}</span></span>
    } @else {
      <span class="pj-figure-value">{{ value() }}</span>
    }
    @if (context()) { <span class="pj-figure-context">{{ context() }}</span> }
  `,
})
export class FigureComponent {
  readonly label = input.required<string>();
  readonly value = input.required<string>();
  /** The exact value behind a short one, for screen readers and the tooltip. */
  readonly exact = input<string>('');
  readonly context = input<string>('');
}
