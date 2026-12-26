import { Component, computed, input } from '@angular/core';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { FncPlanCheck } from '../fnc-utils';

/** A fire plan against the building code, block by block: what falls short first, what is met kept in a line to open. */
@Component({
  selector: 'app-fnc-plan-checks',
  standalone: true,
  imports: [IconComponent],
  template: `
    <p class="sum" [class.ok]="!short()"><app-icon [name]="short() ? 'ri-error-warning-line' : 'ri-shield-check-line'" [size]="20"></app-icon> {{ short() ? short() + (short() === 1 ? ' point falls' : ' points fall') + ' short of the building code' : 'Meets the building code' }}</p>
    @for (g of groups(); track g.name) {
      <h4>{{ g.name }}</h4>
      @if (g.bad.length) { <ul>@for (c of g.bad; track c.code) { <li><b>{{ c.en }}</b><span>{{ says(c) }}</span></li> }</ul> }
      @if (g.good.length) { <details><summary>{{ g.good.length }} {{ g.good.length === 1 ? 'point' : 'points' }} met</summary><ul class="met">@for (c of g.good; track c.code) { <li><b>{{ c.en }}</b><span>{{ says(c) }}</span></li> }</ul></details> }
    }
  `,
  styles: `
    :host { display: block; }
    .sum { display: flex; gap: var(--pj-space-2); align-items: center; margin: 0; font-weight: var(--pj-weight-bold); color: var(--pj-problem-ink); }
    .sum.ok { color: var(--pj-done-ink); }
    h4 { margin: var(--pj-space-4) 0 var(--pj-space-1); font-size: var(--pj-text-body); color: var(--pj-navy); }
    ul { display: grid; gap: var(--pj-space-2); margin: 0; padding: 0; list-style: none; }
    li { padding-left: var(--pj-space-3); border-left: 3px solid var(--pj-problem-ink); }
    .met li { border-left-color: var(--pj-done-ink); }
    li b, li span { display: block; }
    li span { color: var(--pj-slate); font-size: var(--pj-text-small); }
    summary { display: flex; align-items: center; min-height: var(--pj-touch-min); color: var(--pj-teal-ink); cursor: pointer; }
    summary:focus-visible { outline: var(--pj-focus-ring); outline-offset: 1px; }
  `,
})
export class FncPlanChecksComponent {
  readonly checks = input.required<FncPlanCheck[]>();
  readonly short = computed(() => this.checks().filter((c) => c.state !== 'OK').length);
  readonly says = (c: FncPlanCheck) => (c.required === 'Needed' ? (c.state === 'OK' ? 'On the plan' : 'Needed, but not on the plan') : `${c.state === 'MISSING' ? 'Not given' : c.proposed}, needs ${c.required}`);
  readonly groups = computed(() => {
    const names = [...new Set(this.checks().map((c) => c.block))];
    return names.map((n) => { const of = this.checks().filter((c) => c.block === n); return { name: n || 'The way in for a fire engine', bad: of.filter((c) => c.state !== 'OK'), good: of.filter((c) => c.state === 'OK') }; });
  });
}
