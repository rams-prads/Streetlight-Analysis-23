import { Component, computed, input, output } from '@angular/core';
import { InvOptions } from '../../../core/models/inv.model';
import { InvLevelsComponent } from './inv-levels.component';
import { InvListComponent } from './inv-list.component';
import { InvToBuyComponent } from './inv-to-buy.component';
import { InvYearPlanComponent } from './inv-year-plan.component';

export const PLAN_TABS = [
  { key: 'now', text: 'To buy now' }, { key: 'levels', text: 'Levels' }, { key: 'year', text: 'The year’s plan' }, { key: 'contracts', text: 'Rate contracts' }, { key: 'suppliers', text: 'Suppliers' },
] as const;

/** Planning what to buy (SRS INV-FR-003): each tab has an address of its own, so it can be linked to and gone back to. */
@Component({
  selector: 'app-inv-plan',
  standalone: true,
  imports: [InvLevelsComponent, InvListComponent, InvToBuyComponent, InvYearPlanComponent],
  template: `
    <div class="tpl-tabs inv-tabs" role="tablist" aria-label="Planning" (keydown)="step($event)">@for (t of tabs; track t.key) { <button type="button" role="tab" [id]="'inv-pt-' + t.key" aria-controls="inv-pt-panel" [attr.aria-selected]="on() === t.key" [attr.tabindex]="on() === t.key ? 0 : -1" (click)="open(t.key)">{{ t.text }}</button> }</div>
    <div id="inv-pt-panel" role="tabpanel" class="inv-panel" [attr.aria-labelledby]="'inv-pt-' + on()">
      @switch (on()) {
        @case ('levels') { <app-inv-levels [o]="o()" (navigate)="navigate.emit($event)" /> }
        @case ('year') { <app-inv-year-plan [o]="o()" (navigate)="navigate.emit($event)" /> }
        @case ('contracts') { <app-inv-list kind="contracts" [o]="o()" (navigate)="navigate.emit($event)" /> }
        @case ('suppliers') { <app-inv-list kind="suppliers" [o]="o()" (navigate)="navigate.emit($event)" /> }
        @default { <app-inv-to-buy [o]="o()" (navigate)="navigate.emit($event)" /> }
      }
    </div>
  `,
})
export class InvPlanComponent {
  readonly o = input.required<InvOptions>();
  readonly view = input('');
  readonly navigate = output<string>();
  readonly tabs = PLAN_TABS;
  readonly on = computed(() => PLAN_TABS.find((t) => t.key === this.view())?.key || 'now');

  open(key: string): void {
    this.navigate.emit(key === 'now' ? 'plan' : `plan/${key}`);
  }

  step(e: KeyboardEvent): void {
    const by = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
    if (!by) return;
    e.preventDefault();
    const key = this.tabs[(this.tabs.findIndex((t) => t.key === this.on()) + by + this.tabs.length) % this.tabs.length].key;
    this.open(key);
    setTimeout(() => document.getElementById(`inv-pt-${key}`)?.focus(), 60);
  }
}
