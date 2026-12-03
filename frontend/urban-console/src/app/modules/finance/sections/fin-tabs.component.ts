import { Component, input, model } from '@angular/core';

export interface FinTab {
  id: string;
  label: string;
  count?: number;
}

/** A row of choices where one is on: the parts of a screen, or which module is shown. */
@Component({
  selector: 'app-fin-tabs',
  standalone: true,
  host: { class: 'fin-tabs', role: 'group', '[attr.aria-label]': 'label()' },
  template: `
    @for (t of tabs(); track t.id) {
      <button type="button" [attr.aria-pressed]="t.id === value()" (click)="value.set(t.id)">
        {{ t.label }}@if (t.count) { <span class="fin-tab-count">{{ t.count }}</span> }
      </button>
    }
  `,
})
export class FinTabsComponent {
  readonly tabs = input.required<FinTab[]>();
  readonly value = model.required<string>();
  readonly label = input('Choose what to show');
}
