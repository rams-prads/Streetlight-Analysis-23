import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { TrlDayClose } from '../../../../core/models/trl.model';
import { TrlService } from '../../../../core/services/trl.service';
import { dateText, moneyExact } from '../../../../shared/format/pj-format';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../trl-utils';

/** The cashier counts the cash a licensing officer hands over at the end of the day; any shortfall stays on the close. */
@Component({
  selector: 'app-trl-verify-close',
  standalone: true,
  imports: [FormsModule, FieldComponent, SidePanelComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Check the day's cash" (closed)="closed.emit()">
      @if (close(); as c) {
        <form class="pj-form-stack" id="trl-verify-form" (submit)="$event.preventDefault(); save()" novalidate>
          <dl class="pj-summary">
            <div class="pj-summary-row"><dt>Counter</dt><dd>{{ c.collectorName }}, {{ date(c.closeDate) }}</dd></div>
            <div class="pj-summary-row"><dt>Receipts</dt><dd>{{ c.receiptCount }}</dd></div>
            <div class="pj-summary-row"><dt>Cash on the receipts</dt><dd>{{ money(c.systemCash) }}</dd></div>
            <div class="pj-summary-row"><dt>Cash the officer counted</dt><dd>{{ money(c.declaredCash) }}</dd></div>
          </dl>
          @if (problem()) { <p class="trl-problem" role="alert">{{ problem() }}</p> }
          <pj-field label="Cash you received" hint="Rupees"><input class="pj-input short" type="number" min="0" step="0.01" name="received" [(ngModel)]="received" /></pj-field>
          <pj-field label="Remark" hint="Needed when the cash differs"><input class="pj-input" name="remark" maxlength="500" [(ngModel)]="remark" /></pj-field>
        </form>
      }
      <div pjPanelFoot class="trl-foot">
        <button type="submit" form="trl-verify-form" class="pj-btn pj-btn-main" [disabled]="busy()">Record the cash received</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class TrlVerifyCloseComponent {
  readonly open = input(false);
  readonly close = input<TrlDayClose | null>(null);
  readonly closed = output<void>();
  readonly done = output<string>();
  private trl = inject(TrlService);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly money = moneyExact;
  readonly date = dateText;
  received: number | null = null;
  remark = '';

  constructor() {
    effect(() => {
      const open = this.open();
      const c = this.close();
      untracked(() => {
        if (!open || !c) return;
        this.received = c.declaredCash;
        this.remark = '';
        this.problem.set('');
      });
    });
  }

  save(): void {
    const c = this.close();
    if (!c || this.received === null || this.received < 0) return this.problem.set('Give the cash you received.');
    if (Number(this.received) !== c.systemCash && this.remark.trim().length < 3) return this.problem.set('Say why the cash differs from the receipts.');
    this.busy.set(true);
    this.trl.post<TrlDayClose>(`/counter/day-closes/${c.id}/verify`, { receivedCash: Number(this.received), remark: this.remark.trim() || null }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.done.emit(r.variance ? `Checked, ${moneyExact(Math.abs(r.variance))} ${r.variance < 0 ? 'short' : 'over'}. Finance banks it next.` : 'Checked: the cash matches. Finance banks it next.');
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
