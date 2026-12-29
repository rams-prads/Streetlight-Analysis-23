import { Component, computed, input, model } from '@angular/core';
import { TrlSpotGiven, TrlSpotKind } from '../../../core/models/trl.model';
import { FieldComponent } from '../../../shared/ui';

/** "Ground floor", "Floor 2", "Basement 1". */
export function floorText(n: number): string {
  return n === 0 ? 'Ground floor' : n < 0 ? `Basement ${-n}` : `Floor ${n}`;
}

/**
 * Where in its building a trade is: for a part of a building, what the part holds and its floor (a tower or a hoarding is
 * always on the roof); for an ordinary shop, only the floor. The floors come from the property tax record.
 */
@Component({
  selector: 'app-trl-spot',
  standalone: true,
  imports: [FieldComponent],
  template: `
    <div class="trl-grid2">
      @if (part()) {
        <pj-field label="What is in this part of the building?">
          <select class="pj-input" (change)="setKind($any($event.target).value)">
            <option value="" [selected]="!known()">Choose one</option>
            @for (k of kinds(); track k.code) { <option [value]="k.code" [selected]="value()?.kind === k.code">{{ k.name }}</option> }
          </select>
        </pj-field>
      }
      @if (roof()) {
        <p class="trl-note trl-spot-roof">On the roof. The city records it as part of the roof for property tax.</p>
      } @else {
        <pj-field [label]="part() ? 'Which floor is it on?' : 'Which floor is the shop on?'" [hint]="part() ? 'From the property tax record' : 'Leave it if the shop uses the whole building'">
          <select class="pj-input" (change)="setFloor($any($event.target).value)">
            <option value="" [selected]="value()?.floorNo == null">{{ part() ? 'Choose the floor' : 'The whole building' }}</option>
            @for (f of floors(); track f) { <option [value]="f" [selected]="value()?.floorNo === f">{{ text(f) }}</option> }
          </select>
        </pj-field>
      }
    </div>
  `,
})
export class TrlSpotComponent {
  readonly kinds = input<TrlSpotKind[]>([]);
  readonly floors = input<number[]>([]);
  /** A part of a building (an ATM, a kiosk, a tower), and not a shop of its own. */
  readonly part = input(false);
  readonly value = model<TrlSpotGiven | null>(null);
  readonly text = floorText;
  readonly known = computed(() => this.kinds().some((k) => k.code === this.value()?.kind));
  readonly roof = computed(() => this.part() && !!this.kinds().find((k) => k.code === this.value()?.kind)?.roof);

  setKind(code: string): void {
    if (!code) return this.value.set(null);
    const roof = !!this.kinds().find((k) => k.code === code)?.roof;
    this.value.set({ kind: code, onRoof: roof, floorNo: roof ? null : (this.value()?.floorNo ?? null) });
  }

  setFloor(value: string): void {
    const floorNo = value === '' ? null : Number(value);
    if (this.part()) this.value.set({ kind: this.value()?.kind ?? '', onRoof: false, floorNo });
    else this.value.set(floorNo === null ? null : { kind: 'WHOLE', onRoof: false, floorNo });
  }
}

/** Why the place given is not enough, or an empty string. */
export function spotProblem(s: TrlSpotGiven | null, part: boolean): string {
  if (!part) return '';
  if (!s?.kind) return 'Say what is in this part of the building.';
  return s.onRoof || s.floorNo !== null ? '' : 'Say which floor it is on.';
}
