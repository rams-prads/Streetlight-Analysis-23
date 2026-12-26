import { Component, inject, input, signal } from '@angular/core';
import { printArea } from '../../modules/property-tax/ptx-utils';
import { dateText, moneyExact } from '../format/pj-format';
import { FrameContextService } from '../frame/frame-context.service';
import { RegisterApi, refusalText } from '../register';
import { SidePanelComponent, SkeletonComponent } from '../ui';
import { FeeReceipt, modeText } from './fee-utils';

/** A receipt as it prints, in the side panel: `show(no)` fetches and opens it. */
@Component({
  selector: 'pj-fee-receipt',
  standalone: true,
  imports: [SidePanelComponent, SkeletonComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="'Receipt ' + no()" (closed)="open.set(false)">
      @if (problem()) { <div class="ptx-alert error" role="alert">{{ problem() }}</div> }
      @else if (receipt(); as r) {
        <article class="ptx-doc ptx-print-area" [attr.aria-label]="'Receipt ' + r.receiptNo">
          <header class="ptx-doc-head">
            <div class="ptx-doc-logo" aria-hidden="true">{{ frame.cityShort() }}</div>
            <div><div class="ptx-doc-org">{{ frame.cityName() }}</div><div class="ptx-doc-sub">{{ module() }}</div></div>
            <div class="ptx-doc-kind">Receipt</div>
          </header>
          <div class="ptx-doc-grid">
            <div><span>Receipt number</span><b>{{ r.receiptNo }}</b></div>
            <div><span>Date</span><b>{{ date(r.date) }}</b></div>
            <div><span>Received from</span><b>{{ r.payerName || r.name }}</b></div>
            <div><span>Application</span><b>{{ r.refNo }}</b></div>
            <div><span>For</span><b>{{ r.title }}</b></div>
            <div><span>Way of paying</span><b>{{ mode(r.mode) }}@if (r.reference) {, {{ r.reference }}}</b></div>
          </div>
          <div class="ptx-doc-sums">
            @for (p of r.parts; track $index) { <div><span>{{ p.en }}</span><b>{{ money(p.amount) }}</b></div> }
            <div class="total"><span>Total received</span><b>{{ money(r.amount) }}</b></div>
          </div>
          <p class="ptx-doc-note">Code {{ r.code }}. Made by computer, so it needs no signature.</p>
        </article>
      } @else { <pj-skeleton shape="block" height="320px" /> }
      <div pjPanelFoot class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" [disabled]="!receipt()" (click)="print()">Print it</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="open.set(false)">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FeeReceiptComponent {
  readonly api = input.required<RegisterApi>();
  readonly module = input('');
  readonly frame = inject(FrameContextService);
  readonly open = signal(false);
  readonly no = signal('');
  readonly problem = signal('');
  readonly receipt = signal<FeeReceipt | null>(null);
  readonly date = dateText;
  readonly money = moneyExact;
  readonly mode = modeText;

  show(no: string): void {
    this.no.set(no);
    this.problem.set('');
    this.receipt.set(null);
    this.open.set(true);
    this.api().get<FeeReceipt>(`/money/receipts/${encodeURIComponent(no)}`).subscribe({ next: (r) => this.receipt.set(r), error: (e) => this.problem.set(refusalText(e)) });
  }

  print(): void {
    printArea();
  }
}
