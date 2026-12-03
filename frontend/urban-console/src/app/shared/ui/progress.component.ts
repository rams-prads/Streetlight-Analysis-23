import { Component, computed, input } from '@angular/core';
import { percent } from '../format/pj-format';

/**
 * Progress bar (spec section 5): a 6px navy bar on a soft track with the whole percentage beside it. It turns problem red
 * only below a stated threshold, and then says "low" in words, so colour never carries the meaning alone.
 *
 *   <pj-progress label="Ward 3" [value]="64" [lowBelow]="50" />
 */
@Component({
  selector: 'pj-progress',
  standalone: true,
  host: { class: 'pj-progress', '[class.low]': 'low()' },
  template: `
    @if (label()) { <span class="pj-progress-label" [id]="labelId">{{ label() }}</span> }
    <span class="pj-progress-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" [attr.aria-valuenow]="clamped()"
      [attr.aria-valuetext]="text()" [attr.aria-labelledby]="label() ? labelId : null" [attr.aria-label]="label() ? null : 'Progress'">
      <span class="pj-progress-fill" [style.width.%]="clamped()"></span>
    </span>
    <span class="pj-progress-value" aria-hidden="true">{{ text() }}</span>
  `,
})
export class ProgressComponent {
  private static next = 0;
  readonly labelId = `pj-progress-${++ProgressComponent.next}`;

  readonly label = input<string>('');
  /** A percentage, 0 to 100. */
  readonly value = input.required<number>();
  /** Below this percentage the bar is red and says "low"; leave unset when nothing is "low". */
  readonly lowBelow = input<number | null>(null);

  readonly clamped = computed(() => Math.min(100, Math.max(0, Number(this.value()) || 0)));
  readonly low = computed(() => this.lowBelow() !== null && this.clamped() < (this.lowBelow() as number));
  readonly text = computed(() => `${percent(this.clamped())}${this.low() ? ' low' : ''}`);
}
