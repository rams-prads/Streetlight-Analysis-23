import { Component, computed, input, signal } from '@angular/core';
import { moneyShort } from '../../../shared/format/pj-format';
import { rupees } from '../uch-utils';

/** One column: the words under it, what it is in full, and one amount for each series. */
export interface UchColumn { label: string; name: string; values: number[]; note?: string }

/** Round steps for a scale from nothing to `most`, three to five of them, the last at or above it. */
export function scaleOf(most: number, whole = false): number[] {
  if (!(most > 0)) return [0, 1];
  const rough = whole ? Math.max(1, most / 4) : most / 4, unit = 10 ** Math.floor(Math.log10(rough));
  const step = (whole ? [1, 2, 5, 10] : [1, 2, 2.5, 5, 10]).map((n) => n * unit).find((s) => s >= rough)!;
  return Array.from({ length: Math.ceil(most / step - 1e-9) + 1 }, (_, i) => i * step);
}

/**
 * Amounts side by side over time, with a scale. The one under the pointer, or chosen with the arrow keys, is read out above the columns;
 * the same figures are in the table underneath.
 *
 *   <app-uch-chart [columns]="days()" [series]="['Received']" about="Received each day" />
 */
@Component({
  selector: 'app-uch-chart',
  standalone: true,
  template: `
    @if (series().length > 1) { <ul class="uch-legend">@for (s of series(); track s; let i = $index) { <li><i [class]="'s' + i"></i>{{ s }}</li> }</ul> }
    <div class="uc-plot" [style.--uc-height]="height()" [style.--uc-foot]="noteHead() ? '2.75rem' : '1.5rem'" role="group" tabindex="0" [attr.aria-label]="about() + '. Use the left and right arrow keys to read each one.'"
      (keydown)="key($event)" (blur)="at.set(-1)" (pointerleave)="at.set(-1)">
      <div class="uc-scale" aria-hidden="true">@for (t of ticks(); track t) { <span [style.bottom.%]="high(t)"><em>{{ short(t) }}</em></span> }</div>
      <div class="uc-cols" aria-hidden="true">
        @for (c of columns(); track $index; let i = $index) {
          <div class="uc-col" [class.on]="at() === i" (pointerenter)="at.set(i)" (pointerdown)="at.set(i)">
            <div class="uc-bars">@for (v of c.values; track $index; let k = $index) { <i [class]="'s' + k" [style.height.%]="high(v)"></i> }</div>
            <span class="uc-label" [class.quiet]="!labelled(i)">{{ c.label }}@if (c.note) { <small>{{ c.note }}</small> }</span>
          </div>
        }
      </div>
      <p class="uc-tip" [class.show]="at() >= 0" [style.left.%]="where()" [style.--uc-shift]="where() / -100" role="status">
        @if (columns()[at()]; as c) { <b>{{ c.name }}</b>@for (v of c.values; track $index; let k = $index) { <span>@if (series().length > 1) { {{ series()[k] }} } {{ exact(v) }}</span> } }
      </p>
    </div>
    <details class="no-print"><summary>The same as a table</summary><div class="pj-table-wrap"><table class="pj-table"><thead><tr><th scope="col">{{ first() }}</th>@for (s of series(); track s) { <th scope="col" class="pj-num">{{ s }}</th> }@if (noteHead()) { <th scope="col" class="pj-num">{{ noteHead() }}</th> }</tr></thead>
      <tbody>@for (c of columns(); track $index) { <tr><td>{{ c.name }}</td>@for (v of c.values; track $index) { <td class="pj-num">{{ exact(v) }}</td> }@if (noteHead()) { <td class="pj-num">{{ c.note || '–' }}</td> }</tr> }</tbody></table></div></details>
  `,
  styles: `
    :host { display: grid; gap: var(--pj-space-3); min-width: 0; }
    .uc-plot { position: relative; height: var(--uc-height); padding: var(--pj-space-6) 0 var(--uc-foot) 3.75rem; border-radius: var(--pj-radius-sm); }
    .uc-plot:focus-visible { outline: var(--pj-focus-ring); outline-offset: 2px; }
    .uc-scale { position: absolute; inset: var(--pj-space-6) 0 var(--uc-foot) 3.75rem; }
    .uc-scale span { position: absolute; left: 0; right: 0; border-top: 1px solid var(--pj-chart-grid); }
    .uc-scale span:first-child { border-color: var(--pj-control-line); }
    .uc-scale em { position: absolute; right: calc(100% + var(--pj-space-2)); top: -0.65em; font-style: normal; font-size: var(--pj-text-caption); line-height: 1.3; color: var(--pj-slate); font-variant-numeric: tabular-nums; white-space: nowrap; }
    .uc-cols { position: relative; display: flex; height: 100%; }
    .uc-col { position: relative; flex: 1 1 0; min-width: 0; display: flex; align-items: flex-end; justify-content: center; }
    .uc-col.on { background: var(--pj-chart-past-col); }
    .uc-bars { display: flex; align-items: flex-end; justify-content: center; gap: 2px; width: 100%; height: 100%; padding: 0 1px; }
    .uc-bars i { flex: 0 1 18px; min-width: 2px; border-radius: 4px 4px 0 0; transition: filter var(--pj-motion-fast) var(--pj-ease); }
    :host ::ng-deep .s0 { background: var(--pj-blue); }
    :host ::ng-deep .s1 { background: var(--pj-chart-ahead); }
    .uc-label { position: absolute; top: calc(100% + var(--pj-space-1)); left: 50%; transform: translateX(-50%); font-size: var(--pj-text-caption); color: var(--pj-slate); text-align: center; white-space: nowrap; line-height: 1.35; }
    .uc-label small { display: block; font-size: inherit; color: var(--pj-navy); font-weight: var(--pj-weight-bold); }
    .uc-label.quiet { visibility: hidden; }
    .uc-tip { position: absolute; top: 0; margin: 0; margin-left: calc(3.75rem * (1 + var(--uc-shift))); display: flex; gap: var(--pj-space-3); padding: 2px var(--pj-space-2); border-radius: var(--pj-radius-sm); background: var(--pj-navy); color: var(--pj-on-dark); font-size: var(--pj-text-small); font-variant-numeric: tabular-nums; white-space: nowrap; pointer-events: none; opacity: 0; transform: translateX(calc(100% * var(--uc-shift))); }
    .uc-tip.show { opacity: 1; }
    summary { min-height: var(--pj-touch-min); display: inline-flex; align-items: center; color: var(--pj-teal-ink); cursor: pointer; }
    summary:focus-visible { outline: var(--pj-focus-ring); outline-offset: 2px; }
  `,
})
export class UchChartComponent {
  readonly columns = input.required<UchColumn[]>();
  readonly series = input.required<string[]>();
  readonly about = input.required<string>();
  /** The heading over the table's first column. */
  readonly first = input('Day');
  readonly noteHead = input('');
  readonly height = input('260px');
  /** Only every so many columns has its label written, counted back from the last. */
  readonly every = input(1);
  readonly at = signal(-1);
  /** Plain numbers, not money. */
  readonly plain = input(false);
  readonly exact = (v: number) => (this.plain() ? v.toLocaleString('en-IN') : rupees(v));
  readonly short = (v: number) => (this.plain() ? v.toLocaleString('en-IN') : moneyShort(v));
  readonly ticks = computed(() => scaleOf(Math.max(0, ...this.columns().flatMap((c) => c.values)), this.plain()));
  readonly where = computed(() => ((Math.max(0, this.at()) + 0.5) / Math.max(1, this.columns().length)) * 100);

  high(v: number): number {
    return (Math.max(0, v) / this.ticks()[this.ticks().length - 1]) * 100;
  }

  labelled(i: number): boolean {
    return (this.columns().length - 1 - i) % this.every() === 0;
  }

  key(e: KeyboardEvent): void {
    const last = this.columns().length - 1, now = this.at();
    const to = e.key === 'ArrowRight' ? Math.min(last, now + 1) : e.key === 'ArrowLeft' ? (now < 0 ? last : Math.max(0, now - 1)) : e.key === 'Home' ? 0 : e.key === 'End' ? last : e.key === 'Escape' ? -1 : null;
    if (to === null) return;
    e.preventDefault();
    this.at.set(to);
  }
}
