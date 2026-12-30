import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { tap } from 'rxjs/operators';
import { InvOptions, InvPage, InvToBuy } from '../../../core/models/inv.model';
import { InvService } from '../../../core/services/inv.service';
import { dateText, plural } from '../../../shared/format/pj-format';
import { PJ_UI, PjRegister } from '../../../shared/ui';
import { can, lastsText, qty, roughly } from '../inv-utils';

/** Why an item is on the list. */
export function whyBuy(x: InvToBuy): string {
  const waits = x.waiting > 0 ? `${plural(x.requests, 'request')} ${x.requests === 1 ? 'waits' : 'wait'} for ${qty(x.waiting, x.unit)}` : '';
  const low = x.reorderQty > 0 && x.free + x.onOrder + x.beingBought - x.waiting <= x.reorderQty ? `to be ordered at ${qty(x.reorderQty, x.unit)}` : '';
  const said = [waits, low].filter(Boolean).join(', ');
  return said.charAt(0).toUpperCase() + said.slice(1);
}
export const buyLink = (rows: Pick<InvToBuy, 'code' | 'suggested'>[]): string => `buy?items=${encodeURIComponent(rows.map((r) => `${r.code}:${r.suggested}`).join(','))}`;

/** What has to be bought now: what requests wait for, then what has run low, most needed first. Tick items and buy them together. */
@Component({
  selector: 'app-inv-to-buy',
  standalone: true,
  imports: [...PJ_UI],
  template: `
    <section class="ptx-register" aria-label="To buy now">
      @if (r.total()) { <p class="inv-say">About <b>{{ rupees(sum()) }}</b> in all@if (waiting()) {. A request waits for <b>{{ waiting() }}</b> of them}</p> }
      <div class="ptx-register-bar"><pj-filter-bar searchLabel="Search items" placeholder="Name or code" [(query)]="r.search" (search)="r.reload()" [showFilters]="false" [updatedAt]="r.loadedAt()" (refresh)="r.load()" /></div>
      @if (r.failed()) { <pj-error-state heading="We could not work out what to buy" (retry)="r.load()" /> } @else {
        <div class="pj-table-wrap">
          <table class="pj-table" [attr.aria-busy]="r.loading()"><caption class="pj-sr-only">To buy now, {{ r.total() }} items</caption>
            <thead><tr>@if (buys()) { <th scope="col" class="inv-th-tick"><label class="inv-tick"><input type="checkbox" [checked]="allOn()" (change)="all($any($event.target).checked)" aria-label="Choose every item on this page" /></label></th> }<th scope="col">Item</th><th scope="col" class="pj-num">In the stores</th><th scope="col" class="pj-num pj-col-md">On its way</th><th scope="col" class="pj-num">To buy</th><th scope="col" class="pj-num pj-col-md">About</th><th scope="col" class="pj-col-lg">How</th></tr></thead>
            @if (r.loading() && !r.rows().length) { <tbody pjSkeletonRows [rows]="6" [columns]="buys() ? 7 : 6"></tbody> } @else {
              <tbody>@for (x of r.rows(); track x.code) { <tr [class.selected]="picked().has(x.code)">
                @if (buys()) { <td class="inv-th-tick"><label class="inv-tick"><input type="checkbox" [checked]="picked().has(x.code)" (change)="pick(x)" [attr.aria-label]="'Buy ' + x.name" /></label></td> }
                <td><button type="button" class="pj-link inv-cell-name" (click)="navigate.emit('items/' + x.code)">{{ x.name }}</button><span class="ptx-cell-note" [class.uch-bad]="x.waiting > 0">{{ why(x) }}</span></td>
                <td class="pj-num">{{ qty(x.free, x.unit) }}<span class="ptx-cell-note">{{ lasts(x) }}</span></td>
                <td class="pj-num pj-col-md">{{ x.onOrder + x.beingBought > 0 ? qty(x.onOrder + x.beingBought, x.unit) : '–' }}@if (x.beingBought > 0) { <span class="ptx-cell-note">{{ x.onOrder > 0 ? 'some still being bought' : 'being bought' }}</span> }</td>
                <td class="pj-num"><b>{{ qty(x.suggested, x.unit) }}</b></td><td class="pj-num pj-col-md">{{ rupees(x.value) }}</td>
                <td class="pj-col-lg">@if (x.contract; as c) { Rate contract<span class="ptx-cell-note">{{ c.vendorName }}, until {{ date(c.validTo) }}</span> } @else { {{ x.onGem ? 'On GeM' : 'By offers' }} }</td></tr> }</tbody> }
          </table>
          @if (!r.loading() && !r.rows().length) { <pj-empty-state icon="ri-check-double-line" [heading]="r.search().trim() ? 'Nothing matches' : 'Nothing has to be bought'" [text]="r.search().trim() ? 'Try other words.' : 'Every item is above its reorder level, and no request waits.'" /> }
          <pj-pagination [loading]="r.loading()" [total]="r.total()" [skip]="r.skip()" [limit]="r.limit()" one="item" many="items" (skipChange)="r.setSkip($event)" (limitChange)="r.setLimit($event)" />
        </div>
      }
      @if (picked().size) { <div class="inv-bar" role="status"><span><b>{{ plural(picked().size, 'item') }}</b> chosen, about <b>{{ rupees(worth()) }}</b></span><div class="pj-btn-row"><button type="button" class="pj-btn pj-btn-main" (click)="buy()">Buy {{ picked().size === 1 ? 'it' : 'them together' }}</button><button type="button" class="pj-btn pj-btn-secondary" (click)="picked.set(emptyPick())">Clear</button></div></div> }
    </section>
  `,
})
export class InvToBuyComponent implements OnInit {
  readonly o = input.required<InvOptions>();
  readonly navigate = output<string>();
  private api = inject(InvService);
  readonly sum = signal(0);
  readonly waiting = signal(0);
  readonly picked = signal(new Map<string, InvToBuy>());
  readonly r = new PjRegister<InvToBuy>((q) => this.api.get<InvPage<InvToBuy> & { value: number; waitingItems: number }>('/to-buy', q).pipe(tap((p) => { this.sum.set(p.value); this.waiting.set(p.waitingItems); })), {});
  readonly buys = computed(() => can(this.o(), 'buy.manage'));
  readonly worth = computed(() => [...this.picked().values()].reduce((s, x) => s + x.value, 0));
  readonly allOn = computed(() => this.r.rows().length > 0 && this.r.rows().every((x) => this.picked().has(x.code)));
  readonly emptyPick = () => new Map<string, InvToBuy>();
  readonly why = whyBuy;
  readonly qty = qty;
  readonly rupees = roughly;
  readonly plural = plural;
  readonly date = dateText;

  ngOnInit(): void {
    this.r.load();
  }

  lasts(x: InvToBuy): string {
    return x.free > 0 ? lastsText(x) : '';
  }

  pick(x: InvToBuy): void {
    this.picked.update((m) => { const n = new Map(m); if (!n.delete(x.code)) n.set(x.code, x); return n; });
  }

  all(on: boolean): void {
    this.picked.update((m) => { const n = new Map(m); this.r.rows().forEach((x) => (on ? n.set(x.code, x) : n.delete(x.code))); return n; });
  }

  buy(): void {
    this.navigate.emit(buyLink([...this.picked().values()]));
  }
}
