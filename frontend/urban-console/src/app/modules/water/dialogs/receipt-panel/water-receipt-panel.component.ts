import { Component, computed, input, output } from '@angular/core';
import { WaterAccess, WaterReceipt } from '../../../../core/models/water.model';
import { dateText, moneyExact } from '../../../../shared/format/pj-format';
import { PjSummaryRow, PjTone, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';

const MODES: { [code: string]: string } = {
  CASH: 'Cash', CHEQUE: 'Cheque', DD: 'Demand draft', UPI: 'UPI', ONLINE: 'Online', BBPS: 'Bharat BillPay',
};
const CHANNELS: { [code: string]: string } = {
  COUNTER: 'at the counter', FIELD: 'in the field', CSC: 'at a Meeseva or CSC centre', PORTAL: 'online', APP: 'in the app',
  BBPS: 'through Bharat BillPay', WHATSAPP: 'on WhatsApp',
};

/** How a water receipt was paid, in words: "Cheque, at the counter". */
export function waterPaidHow(r: Pick<WaterReceipt, 'paymentMode' | 'channel'>): string {
  const mode = MODES[r.paymentMode] || r.paymentMode;
  const where = CHANNELS[r.channel];
  return where ? `${mode}, ${where}` : mode;
}

/** The status tag of a water receipt: valid, or what happened to it. */
export function waterReceiptTag(r: Pick<WaterReceipt, 'status' | 'paymentMode'>): { tone: PjTone; text: string } {
  if (r.status === 'VALID') return { tone: 'done', text: 'Valid' };
  if (r.status === 'CANCELLED') return { tone: 'problem', text: 'Cancelled' };
  if (r.status === 'BOUNCED') return { tone: 'problem', text: r.paymentMode === 'DD' ? 'Demand draft returned' : 'Cheque returned' };
  return { tone: 'pending', text: (r.status || '').replaceAll('_', ' ').toLowerCase() };
}

/**
 * Record panel for the Water receipts register (PUROJAS spec 5 and 7.2), as in Property Tax: the receipt's facts (money exact
 * to the paisa), showing the printable receipt as the main action, and cancelling or recording a returned cheque beside it.
 */
@Component({
  selector: 'app-water-receipt-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="receipt()?.receiptNo" (closed)="closed.emit()">
      @if (receipt()) { <pj-tag pjPanelTag [tone]="tag().tone">{{ tag().text }}</pj-tag> }
      <pj-summary-list [rows]="facts()" />

      <div pjPanelFoot class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="show.emit(receipt()!.receiptNo)" [disabled]="!receipt()">Show the receipt</button>
        @if (canCancel()) {
          <button type="button" class="pj-btn pj-btn-secondary" (click)="cancelReceipt.emit(receipt()!)">Cancel the receipt</button>
        }
        @if (canReturn()) {
          <button type="button" class="pj-btn pj-btn-danger" (click)="chequeReturn.emit(receipt()!)">Record a returned cheque</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class WaterReceiptPanelComponent {
  readonly access = input.required<WaterAccess>();
  /** Kept after closing so the panel does not empty while it slides away. */
  readonly receipt = input<WaterReceipt | null>(null);
  readonly open = input<boolean>(false);
  readonly closed = output<void>();
  /** Show the printable receipt for this number. */
  readonly show = output<string>();
  readonly cancelReceipt = output<WaterReceipt>();
  readonly chequeReturn = output<WaterReceipt>();

  readonly tag = computed(() => waterReceiptTag(this.receipt() ?? { status: 'VALID', paymentMode: 'CASH' }));

  readonly facts = computed<PjSummaryRow[]>(() => {
    const r = this.receipt();
    if (!r) return [];
    const rows: PjSummaryRow[] = [];
    if (r.consumerNo) rows.push({ label: 'Consumer number', value: r.consumerNo, mono: true });
    if (r.applicationNo) rows.push({ label: 'Application number', value: r.applicationNo, mono: true });
    if (r.bookingNo) rows.push({ label: 'Booking', value: r.bookingNo, mono: true });
    rows.push({ label: 'Date', value: dateText(r.receiptDate) });
    rows.push({ label: 'Amount', value: moneyExact(r.amount) });
    rows.push({ label: 'Paid by', value: waterPaidHow(r) });
    if (r.instrumentNo) {
      const what = r.paymentMode === 'CHEQUE' ? 'Cheque number' : r.paymentMode === 'DD' ? 'Demand draft number' : 'Reference';
      rows.push({ label: what, value: r.instrumentBank ? `${r.instrumentNo}, ${r.instrumentBank}` : r.instrumentNo, mono: !r.instrumentBank });
    }
    if (r.gatewayTxnId) rows.push({ label: 'Online reference', value: r.gatewayTxnId, mono: true });
    if (r.payerName) rows.push({ label: 'Payer', value: r.payerMobileMasked ? `${r.payerName}, ${r.payerMobileMasked}` : r.payerName });
    rows.push({ label: 'Taken by', value: r.collectedBy });
    if (r.moneyRealisedOn) rows.push({ label: 'Money reached the bank', value: dateText(r.moneyRealisedOn) });
    if (r.statusReason) rows.push({ label: r.status === 'BOUNCED' ? 'Bank reason' : 'Reason', value: r.statusReason });
    return rows;
  });

  private can(p: string): boolean {
    return this.access().permissions.includes(p);
  }

  readonly canCancel = computed(() => this.receipt()?.status === 'VALID' && this.can('approval.request'));
  readonly canReturn = computed(() => {
    const r = this.receipt();
    return !!r && r.status === 'VALID' && (r.paymentMode === 'CHEQUE' || r.paymentMode === 'DD') && this.can('payment.cheque_return');
  });
}
