import { Component, input } from '@angular/core';
import { dateText, moneyExact } from '../format/pj-format';
import { RegisterApi } from '../register';
import { FeeReceiptComponent } from './fee-receipt.component';
import { FeeMoney, modeText, refundTag } from './fee-utils';

/** Receipts and refunds of one application, each receipt to open and print. Draws nothing while there are none. */
@Component({
  selector: 'pj-fee-lines',
  standalone: true,
  imports: [FeeReceiptComponent],
  template: `
    <pj-fee-receipt #receipt [api]="api()" [module]="module()" />
    <ul>
      @for (r of money().receipts; track r.receiptNo) { <li><span><b>{{ r.receiptNo }}</b><small>{{ date(r.date) }}, {{ mode(r.mode) }}</small></span><strong>{{ exact(r.amount) }}</strong><button type="button" class="pj-btn pj-btn-tertiary" (click)="receipt.show(r.receiptNo)">See it<span class="pj-sr-only">: {{ r.receiptNo }}</span></button></li> }
      @for (r of money().refunds; track r.refundNo) { <li><span><b>To give back, {{ r.refundNo }}</b><small>{{ refund(r.state) }}@if (r.note) {: {{ r.note }}}</small></span><strong>{{ exact(r.amount) }}</strong></li> }
    </ul>
  `,
  styles: `
    ul { margin: var(--pj-space-2) 0 0; padding: 0; list-style: none; }
    li { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: var(--pj-space-1) var(--pj-space-3); align-items: center; min-height: 56px; padding: var(--pj-space-2) 0; border-top: 1px solid var(--pj-line-soft); }
    li:first-child { border-top: 0; }
    b { font-weight: var(--pj-weight-bold); overflow-wrap: anywhere; }
    small { display: block; color: var(--pj-slate); font-size: var(--pj-text-small); }
    strong { font-variant-numeric: tabular-nums; white-space: nowrap; }
    @media (min-width: 768px) { li { grid-template-columns: minmax(0, 1fr) auto 5rem; } }
  `,
})
export class FeeLinesComponent {
  readonly money = input.required<FeeMoney>();
  readonly api = input.required<RegisterApi>();
  readonly module = input('');
  readonly date = dateText;
  readonly exact = moneyExact;
  readonly mode = modeText;
  readonly refund = (s: string) => refundTag(s).text;
}
