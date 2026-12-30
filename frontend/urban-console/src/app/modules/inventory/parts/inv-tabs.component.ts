import { Component, computed, input, output } from '@angular/core';
import { tabsOf } from '../inv-care';

/** Pages of one kind side by side; each keeps an address of its own. */
@Component({
  selector: 'app-inv-tabs',
  standalone: true,
  template: `
    @if (tabs().length) {
      <nav class="tpl-tabs inv-tabs" aria-label="Pages of this kind">@for (t of tabs(); track t.section) { <button type="button" [attr.aria-current]="t.section === on() ? 'page' : null" (click)="navigate.emit(t.section)">{{ t.text }}</button> }</nav>
    }
  `,
  styles: [':host { display: contents; }'],
})
export class InvTabsComponent {
  readonly on = input.required<string>();
  readonly navigate = output<string>();
  readonly tabs = computed(() => tabsOf(this.on()));
}
