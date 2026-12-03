import { Component, EventEmitter, HostListener, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { WaterDayClose } from '../../../../core/models/water.model';
import { WaterService } from '../../../../core/services/water.service';
import { PjMoneyPipe } from '../../../../shared/format/pj-format.pipes';
import { ErrorSummaryComponent, FieldComponent, PjFormError } from '../../../../shared/ui';
import { errorText, todayIso } from '../../water-utils';

/**
 * A collector or counter closes the day and declares the cash in hand; the cashier then counts it (WB-37). Problems stay on the
 * dialog next to the field, never in a toast, because they are about money.
 */
@Component({
  selector: 'app-water-day-close-dialog',
  standalone: true,
  imports: [FormsModule, PjMoneyPipe, FieldComponent, ErrorSummaryComponent],
  template: `
    <div class="ptx-modal-backdrop" (click)="closed.emit(!!done())"></div>
    <section class="ptx-modal" role="dialog" aria-modal="true" aria-labelledby="wtr-close-title">
      <div class="ptx-modal-head">
        <h2 id="wtr-close-title">Close my day</h2>
      </div>
      <div class="ptx-modal-body">
        @if (done(); as d) {
          <p class="ptx-alert" [class.ok]="d.declaredCash === d.systemCash" [class.warn]="d.declaredCash !== d.systemCash" role="status">
            Your day is closed: {{ d.receiptCount }} {{ d.receiptCount === 1 ? 'receipt' : 'receipts' }}, {{ d.systemCash | pjMoney: 'exact' }} in cash by the receipts.
            @if (d.declaredCash !== d.systemCash) { You declared {{ d.declaredCash | pjMoney: 'exact' }}, which differs. }
            {{ d.systemCash || d.declaredCash ? 'Hand the cash to the cashier to be counted.' : 'There is no cash to hand over.' }}
          </p>
        } @else {
          <form class="ptx-modal-form" (submit)="$event.preventDefault(); submit()" novalidate>
            <pj-error-summary [errors]="errors()" />
            <p class="ptx-muted">All your receipts for the day that are not yet closed are included. Online payments are not part of the cash count.</p>
            <pj-field label="Day" [error]="err('close-date')">
              <input id="close-date" class="pj-input short" type="date" name="closeDate" [max]="today" [(ngModel)]="closeDate" />
            </pj-field>
            <pj-field label="Cash in hand (₹)" hint="Count it before you close the day" [error]="err('close-cash')">
              <input id="close-cash" class="pj-input short" type="number" min="0" step="0.01" inputmode="decimal" name="declaredCash" [(ngModel)]="declaredCash" />
            </pj-field>
            <pj-field label="Note for the cashier" [optional]="true">
              <input id="close-remark" class="pj-input" name="remark" [(ngModel)]="remark" />
            </pj-field>
          </form>
        }
      </div>
      <div class="ptx-modal-foot pj-btn-row">
        @if (done()) {
          <button type="button" class="pj-btn pj-btn-main" (click)="closed.emit(true)">Done</button>
        } @else {
          <button type="button" class="pj-btn pj-btn-main" (click)="submit()" [disabled]="busy()" [attr.aria-busy]="busy()">
            {{ busy() ? 'Closing the day…' : 'Close the day' }}</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit(false)" [disabled]="busy()">Go back</button>
        }
      </div>
    </section>
  `,
})
export class WaterDayCloseDialogComponent {
  /** True once a day was closed, so the list reloads. */
  @Output() closed = new EventEmitter<boolean>();
  private water = inject(WaterService);
  readonly today = todayIso();
  closeDate = todayIso();
  declaredCash: number | null = null;
  remark = '';
  readonly busy = signal(false);
  readonly done = signal<WaterDayClose | null>(null);
  readonly errors = signal<PjFormError[]>([]);

  @HostListener('document:keydown.escape')
  onEscape(): void {
    if (!this.busy()) this.closed.emit(!!this.done());
  }

  err(fieldId: string): string {
    return this.errors().find((e) => e.fieldId === fieldId)?.text || '';
  }

  submit(): void {
    const list: PjFormError[] = [];
    if (!this.closeDate) list.push({ fieldId: 'close-date', text: 'Enter the day you are closing' });
    if (this.declaredCash === null || `${this.declaredCash}` === '' || !(Number(this.declaredCash) >= 0)) {
      list.push({ fieldId: 'close-cash', text: 'Enter the cash in hand, or 0 if you took none' });
    }
    this.errors.set(list);
    if (list.length) return;
    this.busy.set(true);
    this.water.post<WaterDayClose>('/day-close', { closeDate: this.closeDate, declaredCash: Number(this.declaredCash), remark: this.remark.trim() || null }).subscribe({
      next: (d) => {
        this.busy.set(false);
        this.done.set(d);
      },
      error: (e) => {
        this.busy.set(false);
        this.errors.set([{ fieldId: 'close-cash', text: `The day was not closed: ${errorText(e)}` }]);
      },
    });
  }
}
