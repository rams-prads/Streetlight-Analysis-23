import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinCommitment } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { FieldComponent, PjSummaryRow, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';
import { COMMITMENT_KIND, day, errorText, who } from '../../fin-utils';

/** One order: what bills have used, and closing it to release the rest. */
@Component({
  selector: 'app-fin-commitment-panel',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, SummaryListComponent, TagComponent, FieldComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="order()?.number || 'Order'" (closed)="closed.emit()">
      @if (order(); as c) { <pj-tag pjPanelTag [tone]="c.status === 'OPEN' ? 'pending' : 'neutral'">{{ c.status === 'OPEN' ? 'Open' : 'Closed' }}</pj-tag> }
      @if (order()) {
        <div class="fin-panel">
          @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
          <pj-summary-list [rows]="rows()" />
          @if (closing()) {
            <form class="fin-ask" id="fin-close-order" (submit)="$event.preventDefault(); save()" novalidate>
              <pj-field label="Why it is closed" hint="Whatever bills have not used goes back to the budget"><input class="pj-input" name="reason" maxlength="500" [(ngModel)]="reason" /></pj-field>
            </form>
          }
        </div>
      }
      <div pjPanelFoot class="fin-foot">
        @if (closing()) {
          <button type="submit" form="fin-close-order" class="pj-btn pj-btn-main" [disabled]="busy()">Close the order</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="closing.set(false)">Go back</button>
        } @else {
          @if (order()?.status === 'OPEN' && canManage()) { <button type="button" class="pj-btn pj-btn-secondary" (click)="closing.set(true)">Close the order</button> }
          <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class FinCommitmentPanelComponent {
  readonly order = input<FinCommitment | null>(null);
  readonly open = input(false);
  readonly canManage = input(false);
  readonly closed = output<void>();
  readonly changed = output<void>();

  private fin = inject(FinService);
  readonly closing = signal(false);
  readonly busy = signal(false);
  readonly problem = signal('');
  reason = '';

  readonly rows = computed<PjSummaryRow[]>(() => {
    const c = this.order();
    if (!c) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Left to bill', value: moneyExact(c.remaining) }, { label: 'Value', value: moneyExact(c.amount) }, { label: 'Billed', value: moneyExact(c.billed) },
      { label: 'Kind', value: COMMITMENT_KIND[c.kind] }, { label: 'Number', value: c.reference }, { label: 'Payee', value: c.vendorName },
      { label: 'For', value: c.description }, { label: 'Charged to', value: `${c.accountCode} ${c.accountName} · ${c.functionName} · ${c.fundCode}` },
      { label: 'Ordered on', value: day(c.orderDate) }, { label: 'Recorded by', value: who(c.createdBy) },
    ];
    if (c.overBudgetReason) rows.push({ label: 'Allowed beyond the budget', value: c.overBudgetReason });
    if (c.closeReason) rows.push({ label: 'Closed because', value: c.closeReason });
    return rows;
  });

  constructor() {
    effect(() => {
      this.open();
      this.order();
      untracked(() => {
        this.closing.set(false);
        this.problem.set('');
        this.reason = '';
      });
    });
  }

  save(): void {
    if (this.reason.trim().length < 5) {
      this.problem.set('Say why.');
      return;
    }
    this.busy.set(true);
    this.fin.post(`/commitments/${this.order()!.id}/close`, { reason: this.reason }).subscribe({
      next: () => {
        this.busy.set(false);
        this.changed.emit();
        this.closed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
