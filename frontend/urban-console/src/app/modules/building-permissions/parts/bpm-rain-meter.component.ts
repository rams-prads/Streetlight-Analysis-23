import { Component, computed, input } from '@angular/core';

/** How much rain the structures hold against what one hard shower brings, as a bar with a line at what is needed. */
@Component({
  selector: 'app-bpm-rain-meter',
  standalone: true,
  template: `
    <p><b>{{ holds() ? holds().toLocaleString('en-IN') : 'Nothing yet' }}</b>{{ holds() ? ' cubic metres held,' : ',' }} {{ needs().toLocaleString('en-IN') }} needed</p>
    <span class="rm" aria-hidden="true"><i [class.short]="holds() + 0.05 < needs()" [style.width.%]="full()"></i><em [style.left.%]="mark()"></em></span>
  `,
  styles: `
    :host { display: block; margin-top: var(--pj-space-3); }
    p { margin: 0 0 var(--pj-space-2); }
    .rm { position: relative; display: block; height: 12px; border-radius: var(--pj-radius-full); background: var(--pj-line-soft); }
    .rm i { display: block; height: 100%; border-radius: inherit; background: var(--pj-teal-ink); transition: width var(--pj-motion-base) var(--pj-ease); }
    .rm i.short { background: var(--pj-problem-ink); }
    .rm em { position: absolute; top: -4px; bottom: -4px; width: 2px; margin-left: -1px; background: var(--pj-navy); }
  `,
})
export class BpmRainMeterComponent {
  readonly holds = input.required<number>();
  readonly needs = input.required<number>();
  /** The bar's end is a third past the larger of the two, so the line never sits on its edge. */
  private readonly top = computed(() => Math.max(this.holds(), this.needs(), 0.1) * 1.33);
  readonly full = computed(() => Math.min(100, (this.holds() / this.top()) * 100));
  readonly mark = computed(() => (this.needs() / this.top()) * 100);
}
