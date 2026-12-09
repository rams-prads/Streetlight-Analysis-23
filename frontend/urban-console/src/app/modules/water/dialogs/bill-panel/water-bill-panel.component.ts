import { Component, computed, inject, input, output } from '@angular/core';
import { Router } from '@angular/router';
import { WaterBill } from '../../../../core/models/water.model';
import { dateText, moneyExact } from '../../../../shared/format/pj-format';
import { PjSummaryRow, PjTone, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';

/** How a bill was worked out, in plain words. */
export function billBasisText(basis: string): string {
  return ({ ACTUAL: 'From the meter reading', AVERAGE: 'Estimated from past use', FLAT: 'Flat rate, no meter' } as Record<string, string>)[basis] || basis;
}

/** The tag of a bill: an estimated bill is marked so it can be checked. */
export function billTag(b: Pick<WaterBill, 'basis'>): { tone: PjTone; text: string } {
  if (b.basis === 'AVERAGE') return { tone: 'pending', text: 'Estimated' };
  if (b.basis === 'FLAT') return { tone: 'neutral', text: 'Flat rate' };
  return { tone: 'done', text: 'Metered' };
}

/**
 * Record panel for the bill register (PUROJAS spec 5 and 7.2): whose bill, for which period, how it was worked out and
 * what it adds up to, exact to the paisa. "Show the bill" opens it as printed.
 */
@Component({
  selector: 'app-water-bill-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row()?.consumerName || row()?.consumerNo" (closed)="closed.emit()">
      @if (row()) { <pj-tag pjPanelTag [tone]="tag().tone">{{ tag().text }}</pj-tag> }
      @if (row()?.basis === 'AVERAGE') {
        <p class="ptx-panel-note">No reading was accepted for this cycle, so the use is estimated from earlier bills. It is put right once a reading comes in.</p>
      }
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="show.emit(row()!)" [disabled]="!row()">Show the bill</button>
        @if (canCollect() && row()?.consumerNo) {
          <button type="button" class="pj-btn pj-btn-secondary" (click)="takePayment()">Take payment</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class WaterBillPanelComponent {
  readonly row = input<WaterBill | null>(null);
  readonly open = input<boolean>(false);
  readonly canCollect = input<boolean>(false);
  readonly closed = output<void>();
  readonly show = output<WaterBill>();
  private router = inject(Router);

  readonly tag = computed(() => billTag(this.row() ?? { basis: 'ACTUAL' }));

  readonly facts = computed<PjSummaryRow[]>(() => {
    const b = this.row();
    if (!b) return [];
    const rows: PjSummaryRow[] = [{ label: 'Bill number', value: b.billNo, mono: true }];
    if (b.consumerNo) rows.push({ label: 'Consumer number', value: b.consumerNo, mono: true });
    rows.push({ label: 'For', value: b.periodFrom && b.periodTo ? `${dateText(b.periodFrom)} to ${dateText(b.periodTo)}` : b.cycle });
    rows.push({ label: 'Worked out', value: billBasisText(b.basis) });
    if (b.basis !== 'FLAT') {
      const reads = b.previousReading != null && b.currentReading != null ? ` (meter ${b.previousReading} to ${b.currentReading})` : '';
      rows.push({ label: 'Water used', value: `${b.consumptionKl} kilolitres${reads}` });
    }
    rows.push({ label: 'This bill', value: moneyExact(b.currentDemand) });
    if (b.arrears) rows.push({ label: 'Older dues', value: moneyExact(b.arrears) });
    if (b.penalty) rows.push({ label: 'Late fee', value: moneyExact(b.penalty) });
    if (b.otherDues) rows.push({ label: 'Other charges', value: moneyExact(b.otherDues) });
    if (b.advanceAdjusted) rows.push({ label: 'Paid ahead, taken off', value: `− ${moneyExact(b.advanceAdjusted)}` });
    rows.push({ label: 'To pay', value: `${moneyExact(b.totalPayable)}, by ${dateText(b.dueDate)}` });
    return rows;
  });

  takePayment(): void {
    const no = this.row()?.consumerNo;
    if (no) this.router.navigate(['/modules/wtr', 'collection', 'counter'], { queryParams: { consumerNo: no } });
  }
}
