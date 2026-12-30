import { Component, input, output } from '@angular/core';
import { InvOffer, InvPurchase, InvPurchaseLine } from '../../../core/models/inv.model';
import { dateText, plural } from '../../../shared/format/pj-format';
import { PJ_UI } from '../../../shared/ui';
import { UchPapersComponent } from '../../user-charges/parts/uch-parts';
import { recordText } from '../inv-buying';
import { qty, rupees } from '../inv-utils';

/** Offers beside each other, item by item, the lowest marked (SRS INV-FR-005). Those that do not meet what was asked for stay in sight, greyed. */
@Component({
  selector: 'app-inv-offers',
  standalone: true,
  imports: [...PJ_UI, UchPapersComponent],
  template: `
    @let p = x();
    <div class="inv-offers" tabindex="0" role="region" aria-label="Offers side by side">
      <table><caption class="pj-sr-only">{{ p.quotes.length }} offers for {{ p.title }}, prices for one with tax</caption>
        <thead><tr><td></td>@for (q of p.quotes; track q.id) { <th scope="col" [class.chosen]="q.chosen" [class.out]="!q.accepted"><b>{{ q.vendorName }}</b>@if (q.maker) { <small>{{ q.maker }}</small> }
          <span class="inv-offer-tags">@if (q.chosen) { <pj-tag tone="done">Chosen</pj-tag> }@if (q.lowest && p.quotes.length > 1) { <pj-tag tone="info">Lowest</pj-tag> }@if (q.byContract) { <pj-tag tone="neutral">Rate contract</pj-tag> }@if (!q.accepted) { <pj-tag tone="problem">Does not meet it</pj-tag> }</span></th> }</tr></thead>
        <tbody>
          @for (l of p.lines; track l.lineNo) { <tr><th scope="row">{{ l.name }}<small>{{ qty(l.quantity, l.unit) }}</small></th>@for (q of p.quotes; track q.id) { <td [class.chosen]="q.chosen" [class.out]="!q.accepted">{{ rupees(price(q, l)) }}</td> }</tr> }
          <tr class="sum"><th scope="row">In all, with tax</th>@for (q of p.quotes; track q.id) { <td [class.chosen]="q.chosen" [class.out]="!q.accepted"><b>{{ rupees(q.total) }}</b>@if (q.over) { <small>{{ rupees(q.over) }} more</small> }</td> }</tr>
          <tr><th scope="row">Delivers in</th>@for (q of p.quotes; track q.id) { <td [class.chosen]="q.chosen" [class.out]="!q.accepted">{{ plural(q.deliveryDays, 'day') }}</td> }</tr>
          <tr><th scope="row">Holds until</th>@for (q of p.quotes; track q.id) { <td [class.chosen]="q.chosen" [class.out]="!q.accepted"><span [class.uch-bad]="over(q)">{{ q.validUntil ? date(q.validUntil) : 'Not said' }}</span></td> }</tr>
          <tr><th scope="row">So far</th>@for (q of p.quotes; track q.id) { <td [class.chosen]="q.chosen" [class.out]="!q.accepted"><small>{{ q.vendorId ? record(q.record) : 'New to the city' }}</small></td> }</tr>
          @if (hasPapers()) { <tr><th scope="row">The offer itself</th>@for (q of p.quotes; track q.id) { <td [class.chosen]="q.chosen" [class.out]="!q.accepted">@if (q.file) { <app-uch-papers [papers]="[{ ref: q.file, title: 'Open it' }]" /> } @else { <small>Not added</small> }</td> }</tr> }
          @if (refused()) { <tr><th scope="row">What it does not meet</th>@for (q of p.quotes; track q.id) { <td [class.chosen]="q.chosen" [class.out]="!q.accepted"><small>{{ q.refusal || '' }}</small></td> }</tr> }
          @if (p.can.change) { <tr class="act"><th scope="row"><span class="pj-sr-only">What to do</span></th>@for (q of p.quotes; track q.id) { <td [class.chosen]="q.chosen" [class.out]="!q.accepted">
            @if (q.accepted && !q.chosen) { <button type="button" class="pj-btn pj-btn-secondary" [attr.aria-label]="'Choose ' + q.vendorName" (click)="choose.emit(q)">Choose</button> }
            @if (!q.byContract) { <button type="button" class="pj-btn pj-btn-tertiary" [attr.aria-label]="'Take out the offer of ' + q.vendorName" (click)="remove.emit(q)">Take out</button> }</td> }</tr> }
        </tbody></table>
    </div>
  `,
})
export class InvOffersComponent {
  readonly x = input.required<InvPurchase>();
  readonly choose = output<InvOffer>();
  readonly remove = output<InvOffer>();
  readonly qty = qty;
  readonly rupees = rupees;
  readonly plural = plural;
  readonly date = dateText;
  readonly record = recordText;
  readonly hasPapers = () => this.x().quotes.some((q) => q.file);
  readonly refused = () => this.x().quotes.some((q) => q.refusal);

  price(q: InvOffer, l: InvPurchaseLine): number | null {
    return q.lines.find((y) => y.lineNo === l.lineNo)?.withTax ?? null;
  }

  over(q: InvOffer): boolean {
    return !!q.validUntil && ['DRAFT', 'ASKED', 'APPROVED'].includes(this.x().state) && q.validUntil < new Date().toLocaleDateString('en-CA');
  }
}
