import { Component, computed, input } from '@angular/core';
import { InvItem } from '../../../core/models/inv.model';
import { STANDING, qty } from '../inv-utils';

/** How full an item is, from nothing to the most it should be, with the marks for the least and for when to order. What is kept aside is drawn lighter. */
@Component({
  selector: 'app-inv-level',
  standalone: true,
  template: `
    <div class="il" [class.plain]="plain()" role="img" [attr.aria-label]="says()">
      <div class="il-bar"><i [class]="'il-free ' + tone()" [style.width.%]="at(x().free)"></i><i class="il-kept" [style.width.%]="at(x().free + x().kept) - at(x().free)"></i>
        @if (x().maxQty > 0) { @if (x().minQty > 0) { <span class="il-mark least" [style.left.%]="at(x().minQty)"></span> }<span class="il-mark" [style.left.%]="at(x().reorderQty)"></span> }
      </div>
      @if (!plain() && x().maxQty > 0) {
        <div class="il-scale" aria-hidden="true"><span [style.left.%]="at(x().minQty)">Least {{ n(x().minQty) }}</span><span class="up" [style.left.%]="at(x().reorderQty)">Order at {{ n(x().reorderQty) }}</span><span class="end">Most {{ n(x().maxQty) }}</span></div>
      }
    </div>
  `,
  styles: `
    :host { display: block; min-width: 0; }
    .il-bar { position: relative; display: flex; height: 14px; border-radius: var(--pj-radius-full); background: var(--pj-line-soft); }
    .plain .il-bar { height: 8px; }
    .il-bar i { display: block; height: 100%; transition: width var(--pj-motion-base) var(--pj-ease); }
    .il-bar i:first-child { border-radius: var(--pj-radius-full) 0 0 var(--pj-radius-full); }
    .il-free { background: var(--pj-teal-ink); }
    .il-free.problem { background: var(--pj-problem-ink); }
    .il-free.pending { background: var(--pj-pending-ink); }
    .il-kept { background: color-mix(in srgb, var(--pj-teal-ink) 35%, var(--pj-surface)); }
    .il-mark { position: absolute; top: -4px; bottom: -4px; width: 2px; margin-left: -1px; background: var(--pj-navy); }
    .il-mark.least { background: var(--pj-problem-ink); }
    .plain .il-mark { top: -2px; bottom: -2px; }
    .il-scale { position: relative; height: 2.9rem; margin-top: var(--pj-space-2); font-size: var(--pj-text-small); color: var(--pj-slate); }
    .il-scale span { position: absolute; top: 1.4rem; white-space: nowrap; }
    .il-scale .up { top: 0; }
    .il-scale .end { left: auto; right: 0; }
    @media (prefers-reduced-motion: reduce) { .il-bar i { transition: none; } }
  `,
})
export class InvLevelComponent {
  readonly x = input.required<Pick<InvItem, 'free' | 'kept' | 'minQty' | 'reorderQty' | 'maxQty' | 'unit' | 'standing'>>();
  /** Only the bar, for a row of a list. */
  readonly plain = input(false);
  readonly top = computed(() => Math.max(this.x().maxQty, this.x().free + this.x().kept, 1));
  readonly tone = computed(() => { const t = STANDING[this.x().standing].tone; return t === 'problem' || t === 'pending' ? t : ''; });
  readonly n = (v: number) => qty(v, this.x().unit);
  readonly says = computed(() => `${this.n(this.x().free)} free to give${this.x().maxQty ? ` of ${this.n(this.x().maxQty)} at most; the least to keep is ${this.n(this.x().minQty)}, and it is ordered at ${this.n(this.x().reorderQty)}` : ''}`);

  at(v: number): number {
    return Math.max(0, Math.min(100, (100 * v) / this.top()));
  }
}
