import { Component, OnInit, computed, inject, input, model, signal } from '@angular/core';
import { WaterArea } from '../../../core/models/water-network.model';
import { WaterService } from '../../../core/services/water.service';
import { IconComponent } from '../../../shared/components/icon/icon.component';
import { everyRow } from '../network-utils';

/** Pressure zones and DMAs: choose one at a time; each chosen one shows as a tag that can be taken off. A zone stands for its DMAs. */
@Component({
  selector: 'app-water-area-pick',
  standalone: true,
  imports: [IconComponent],
  template: `
    <select class="pj-input" [id]="fieldId()" aria-label="Zones and DMAs" (change)="add($any($event.target))">
      <option value="">{{ failed() ? 'The list could not be loaded' : chosen().length ? 'Add another' : 'Choose a zone or DMA' }}</option>
      @if (zones().length) { <optgroup label="Pressure zones">@for (a of zones(); track a.id) { <option [value]="a.id">{{ a.name }} ({{ a.code }})</option> }</optgroup> }
      @if (dmas().length) { <optgroup label="DMAs">@for (a of dmas(); track a.id) { <option [value]="a.id">{{ a.name }} ({{ a.code }})</option> }</optgroup> }
    </select>
    @if (chosen().length) {
      <ul class="wtr-chips">
        @for (a of chosen(); track a.id) {
          <li><button type="button" (click)="drop(a.id)" [attr.aria-label]="'Take off ' + a.name">{{ a.name }} <app-icon name="ri-close-line" [size]="16"></app-icon></button></li>
        }
      </ul>
    }
  `,
})
export class WaterAreaPickComponent implements OnInit {
  readonly value = model<string[]>([]);
  readonly fieldId = input('wtr-areas');
  private water = inject(WaterService);
  readonly areas = signal<WaterArea[]>([]);
  readonly failed = signal(false);
  readonly chosen = computed(() => this.areas().filter((a) => this.value().includes(a.id)));
  private readonly left = computed(() => this.areas().filter((a) => !this.value().includes(a.id)));
  readonly zones = computed(() => this.left().filter((a) => a.kind === 'ZONE'));
  /** A DMA whose zone is chosen is already in. */
  readonly dmas = computed(() => this.left().filter((a) => a.kind === 'DMA' && !this.value().includes(a.parent?.id || '')));

  ngOnInit(): void {
    everyRow<WaterArea>(this.water, '/network/areas', { active: true }).subscribe({ next: (list) => this.areas.set(list), error: () => this.failed.set(true) });
  }

  add(select: HTMLSelectElement): void {
    const id = select.value;
    if (id) {
      const inside = this.areas().filter((a) => a.parent?.id === id).map((a) => a.id);
      this.value.set([...this.value().filter((x) => !inside.includes(x)), id]);
    }
    select.value = '';
  }

  drop(id: string): void {
    this.value.set(this.value().filter((x) => x !== id));
  }
}

/** One zone or DMA, in a form or a filter. */
@Component({
  selector: 'app-water-area-one',
  standalone: true,
  template: `
    <select class="pj-input" [id]="fieldId()" [attr.aria-label]="label()" (change)="value.set($any($event.target).value)">
      <option value="">{{ failed() ? 'The list could not be loaded' : empty() }}</option>
      @for (a of areas(); track a.id) { <option [value]="a.id" [selected]="a.id === value()">{{ a.name }} ({{ a.code }})</option> }
    </select>
  `,
})
export class WaterAreaOneComponent implements OnInit {
  readonly value = model<string>('');
  readonly kind = input<'' | 'ZONE' | 'DMA'>('DMA');
  readonly fieldId = input('wtr-area');
  readonly label = input('DMA');
  readonly empty = input('Choose a DMA');
  private water = inject(WaterService);
  readonly areas = signal<WaterArea[]>([]);
  readonly failed = signal(false);

  ngOnInit(): void {
    everyRow<WaterArea>(this.water, '/network/areas', { kind: this.kind(), active: true }).subscribe({ next: (list) => this.areas.set(list), error: () => this.failed.set(true) });
  }
}
