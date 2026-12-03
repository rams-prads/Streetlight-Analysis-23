import { Component, input, output } from '@angular/core';
import { IconComponent } from '../components/icon/icon.component';
import { moneyExact } from '../format/pj-format';
import { PjTone, TagComponent } from '../ui/tag.component';

/**
 * "What you owe" (spec 7.3), the first thing under the greeting on both citizen portals: a water-blue band with the amount
 * to the paisa, one sentence about it, and the one Pay button. With nothing to pay the band is green and has no button.
 *
 *   <pj-owe label="You owe" [amount]="due" line="Pay by 31 Dec 2026." payLabel="Pay my bill" (pay)="go('pay')" />
 */
@Component({
  selector: 'pj-owe',
  standalone: true,
  imports: [IconComponent, TagComponent],
  host: { class: 'pj-owe', '[class.clear]': '!payLabel() && (amount() ?? 0) <= 0' },
  template: `
    <div class="pj-owe-text">
      <span class="pj-owe-label">{{ label() }} @if (tag()) { <pj-tag [tone]="tone()">{{ tag() }}</pj-tag> }</span>
      @if (amount() !== null) { <span class="pj-owe-amount">{{ exact(amount()) }}</span> }
      @if (line()) { <p class="pj-owe-line">{{ line() }}</p> }
    </div>
    @if (payLabel()) {
      <button type="button" class="pj-btn pj-btn-main pj-owe-pay" (click)="pay.emit()" [disabled]="busy()" [attr.aria-busy]="busy()">
        {{ payLabel() }} <app-icon name="ri-arrow-right-line" [size]="20"></app-icon>
      </button>
    }
    <ng-content></ng-content>
    <svg class="pj-owe-wave" viewBox="0 0 1200 80" preserveAspectRatio="none" aria-hidden="true"><path d="M0 45 C200 5 400 75 600 40 S1000 5 1200 45 V80 H0Z"></path></svg>
  `,
})
export class OweComponent {
  readonly label = input.required<string>();
  readonly amount = input<number | null>(null);
  readonly line = input<string>('');
  readonly tag = input<string>('');
  readonly tone = input<PjTone>('neutral');
  /** Empty hides the button: there is nothing to pay. */
  readonly payLabel = input<string>('');
  readonly busy = input<boolean>(false);
  readonly pay = output<void>();
  readonly exact = moneyExact;
}

/** One thing in a citizen's list: a bill, a property, a complaint. The state is always a word. */
export interface PjItem {
  id: string;
  title: string;
  sub?: string;
  value?: string;
  tag?: string;
  tone?: PjTone;
}

/**
 * The state of each item (spec 7.3) as a list: two lines of text, the amount, and a Paid / Due / Late tag. Rows open the
 * item unless the list is read-only.
 *
 *   <pj-item-list [items]="bills()" (open)="show($event)" />
 */
@Component({
  selector: 'pj-item-list',
  standalone: true,
  imports: [IconComponent, TagComponent],
  template: `
    <ul class="pj-items">
      @for (item of items(); track item.id) {
        <li>
          <button type="button" class="pj-item" [class.static]="readonly()" [disabled]="readonly()" (click)="open.emit(item)">
            <span class="pj-item-text">
              <span class="pj-item-title">{{ item.title }}</span>
              @if (item.sub) { <span class="pj-item-sub">{{ item.sub }}</span> }
            </span>
            <span class="pj-item-end">
              @if (item.value) { <span class="pj-item-value">{{ item.value }}</span> }
              @if (item.tag) { <pj-tag [tone]="item.tone ?? 'neutral'">{{ item.tag }}</pj-tag> }
            </span>
            @if (!readonly()) { <app-icon class="pj-item-chevron" name="ri-arrow-right-s-line" [size]="20"></app-icon> }
          </button>
        </li>
      }
    </ul>
  `,
})
export class ItemListComponent {
  readonly items = input.required<PjItem[]>();
  readonly readonly = input<boolean>(false);
  readonly open = output<PjItem>();
}

/** One service a citizen can use from the page. */
export interface PjService {
  id: string;
  title: string;
  sub: string;
  icon: string;
  count?: number;
}

/**
 * The services of a citizen page as a grid of tiles (spec 7.3): an icon, the service in a few words and one line on what
 * it gives. The whole tile is the button.
 *
 *   <pj-service-tiles [services]="services()" (open)="act($event.id)" />
 */
@Component({
  selector: 'pj-service-tiles',
  standalone: true,
  imports: [IconComponent],
  template: `
    <ul class="pj-tiles">
      @for (s of services(); track s.id) {
        <li>
          <button type="button" class="pj-tile" (click)="open.emit(s)">
            <span class="pj-tile-icon"><app-icon [name]="s.icon" [size]="22"></app-icon></span>
            <span class="pj-tile-title">{{ s.title }} @if (s.count) { <span class="pj-tile-count">{{ s.count }}</span> }</span>
            <span class="pj-tile-sub">{{ s.sub }}</span>
          </button>
        </li>
      }
    </ul>
  `,
})
export class ServiceTilesComponent {
  readonly services = input.required<PjService[]>();
  readonly open = output<PjService>();
}
