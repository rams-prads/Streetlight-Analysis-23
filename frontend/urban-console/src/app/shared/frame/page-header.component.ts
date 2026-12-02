import { Component, Input } from '@angular/core';

/**
 * Page header (spec 4.4): the title and one line saying what the page is for; on the right at most one main action and one
 * optional secondary action, projected in. No Refresh button and no period picker here: those belong to a list's filter bar.
 * The tenancy level, when given, is a tooltip on the title (AGENTS.md 3.2).
 */
@Component({
  selector: 'pj-page-header',
  standalone: true,
  host: { class: 'pj-page-head no-print', '[class.citizen]': "size === 'citizen'" },
  template: `
    <div>
      <h1 class="pj-page-title" [attr.data-tooltip]="tenancy || null" [attr.title]="tenancy || null">{{ title }}</h1>
      @if (hint) { <p class="pj-page-hint">{{ hint }}</p> }
    </div>
    <div class="pj-page-actions"><ng-content></ng-content></div>
  `,
})
export class PageHeaderComponent {
  @Input() title = '';
  @Input() hint = '';
  /** Tooltip naming the tenancy level, e.g. "Level 2 — City / ULB municipal body". */
  @Input() tenancy = '';
  /** Staff titles are 24px; citizen titles 32px. */
  @Input() size: 'staff' | 'citizen' = 'staff';
}
