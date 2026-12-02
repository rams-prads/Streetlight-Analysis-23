import { Component, computed, input, output } from '@angular/core';
import { DemandRow } from '../../../../../core/models/ptx.model';
import { dateText, moneyExact } from '../../../../../shared/format/pj-format';
import { PjSummaryRow, PjTone, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../../shared/ui';

/** Whether the bill reached the owner. */
export function deliveryTag(b: Pick<DemandRow, 'deliveryStatus'>): { tone: PjTone; text: string } {
  if (b.deliveryStatus === 'DELIVERED') return { tone: 'done', text: 'Delivered' };
  if (b.deliveryStatus === 'NOT_DELIVERED') return { tone: 'problem', text: 'Could not deliver' };
  return { tone: 'pending', text: 'To hand out' };
}

/**
 * Record panel for the bills register (PUROJAS spec 5 and 7.2): the bill's amount exact to the paisa, its pay-by date and
 * whether it reached the owner. Showing the printable bill is the main action; a correction is sent for approval beside it.
 */
@Component({
  selector: 'app-bill-panel',
  standalone: true,
  imports: [SidePanelComponent, SummaryListComponent, TagComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="row()?.demandNo" (closed)="closed.emit()">
      @if (row()) { <pj-tag pjPanelTag [tone]="tag().tone">{{ tag().text }}</pj-tag> }
      <pj-summary-list [rows]="facts()" />
      <div pjPanelFoot class="pj-btn-row">
        <button type="button" class="pj-btn pj-btn-main" (click)="show.emit(row()!.demandNo)" [disabled]="!row()">Show the bill</button>
        @if (canCorrect()) {
          <button type="button" class="pj-btn pj-btn-secondary" (click)="correct.emit(row()!)">Correct the bill</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class BillPanelComponent {
  readonly row = input<DemandRow | null>(null);
  readonly open = input<boolean>(false);
  readonly canCorrect = input<boolean>(false);
  readonly closed = output<void>();
  readonly show = output<string>();
  readonly correct = output<DemandRow>();

  readonly tag = computed(() => deliveryTag(this.row() ?? {}));

  readonly facts = computed<PjSummaryRow[]>(() => {
    const b = this.row();
    if (!b) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Property number (UPIN)', value: b.upin, mono: true },
      { label: 'Address', value: b.address },
      { label: 'For', value: b.periodLabel },
      { label: 'Amount', value: moneyExact(b.amount) },
      { label: 'Pay by', value: dateText(b.dueDate) },
    ];
    if (b.deliveredAt) rows.push({ label: b.deliveryStatus === 'DELIVERED' ? 'Delivered' : 'Tried', value: b.deliveredBy ? `${dateText(b.deliveredAt)}, by ${b.deliveredBy}` : dateText(b.deliveredAt) });
    if (b.deliveryNote) rows.push({ label: 'Note', value: b.deliveryNote });
    return rows;
  });
}
