import { Component, input } from '@angular/core';

/**
 * A licensed share as a bar and its percent (TRL-T20). Below the share the city counts as good, the bar is saffron and the
 * percent is in the pending ink; the key beside each list says so in words, so colour never carries it alone.
 */
@Component({
  selector: 'app-trl-share',
  standalone: true,
  template: `
    <span class="trl-share" [class.low]="low()">
      <span class="trl-share-bar" aria-hidden="true"><i [style.width.%]="share() ?? 0"></i></span>
      <b>{{ share() === null ? 'None known' : share() + '%' }}</b>@if (low()) { <span class="pj-sr-only">, below {{ good() }}%</span> }
    </span>
  `,
})
export class TrlShareComponent {
  readonly share = input.required<number | null>();
  readonly low = input(false);
  readonly good = input(85);
}

/** The key for a list of shares: what the two bar colours mean. */
@Component({
  selector: 'app-trl-share-key',
  standalone: true,
  template: `
    <span class="trl-share-key" aria-hidden="true"><span><i class="low"></i>Below {{ good() }}%</span><span><i></i>{{ good() }}% or more</span></span>
  `,
})
export class TrlShareKeyComponent {
  readonly good = input(85);
}
