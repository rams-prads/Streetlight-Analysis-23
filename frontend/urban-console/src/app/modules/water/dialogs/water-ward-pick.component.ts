import { Component, computed, input, model } from '@angular/core';
import { WaterAccess } from '../../../core/models/water.model';
import { IconComponent } from '../../../shared/components/icon/icon.component';

/** Several wards: choose one at a time from the list; each chosen one shows as a tag that can be taken off. */
@Component({
  selector: 'app-water-ward-pick',
  standalone: true,
  imports: [IconComponent],
  template: `
    <select class="pj-input" [id]="fieldId()" [attr.aria-label]="label()" (change)="add($any($event.target))">
      <option value="">{{ chosen().length ? 'Add another ward' : empty() }}</option>
      @for (w of left(); track w.wardId) { <option [value]="w.wardId">{{ w.wardNumber }} · {{ w.wardName }}</option> }
    </select>
    @if (chosen().length) {
      <ul class="wtr-chips">
        @for (w of chosen(); track w.wardId) {
          <li><button type="button" (click)="value.set(value().filter(notThis(w.wardId)))" [attr.aria-label]="'Take off ward ' + w.wardNumber">
            {{ w.wardNumber }} · {{ w.wardName }} <app-icon name="ri-close-line" [size]="16"></app-icon></button></li>
        }
      </ul>
    }
  `,
})
export class WaterWardPickComponent {
  readonly wards = input.required<WaterAccess['wards']>();
  readonly value = model<string[]>([]);
  readonly fieldId = input('wtr-wards');
  readonly label = input('Wards');
  readonly empty = input('Choose a ward');
  readonly chosen = computed(() => this.wards().filter((w) => this.value().includes(w.wardId)));
  readonly left = computed(() => this.wards().filter((w) => !this.value().includes(w.wardId)));
  readonly notThis = (id: string) => (x: string) => x !== id;

  add(select: HTMLSelectElement): void {
    if (select.value) this.value.set([...this.value(), select.value]);
    select.value = '';
  }
}
