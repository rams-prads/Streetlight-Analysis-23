import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinBankDeposit } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, PjSummaryRow, SidePanelComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';
import { day, errorText, todayIso, who } from '../../fin-utils';

export function depositTag(status: string): { tone: 'done' | 'pending' | 'problem'; text: string } {
  if (status === 'CONFIRMED') return { tone: 'done', text: 'In the bank' };
  if (status === 'MISMATCH') return { tone: 'problem', text: 'Amounts differ' };
  return { tone: 'pending', text: 'Waiting for the bank' };
}

/** One bank deposit in the panel; a second person confirms what the bank credited, which posts it and realises its receipts. */
@Component({
  selector: 'app-fin-deposit-confirm',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, SummaryListComponent, TagComponent, FieldComponent, ConfirmationComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="deposit()?.remittanceNo" (closed)="closed.emit()">
      @if (current(); as d) { <pj-tag pjPanelTag [tone]="tag(d.status).tone">{{ tag(d.status).text }}</pj-tag> }
      @if (current(); as d) {
        <div class="fin-panel">
          @if (justDone()) {
            <pj-confirmation heading="Bank credit confirmed" refLabel="Voucher number" [reference]="d.voucherNo || ''">
              <p>{{ money(d.credited) }} moved into {{ d.bankName }}.@if (!d.voucherNo) { It posts when posting is switched on for this module. }</p>
            </pj-confirmation>
          }
          @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
          <pj-summary-list [rows]="rows()" />
          @if (d.voucherId && !justDone()) { <p><button type="button" class="pj-link" (click)="voucher.emit(d.voucherId)">Voucher {{ d.voucherNo }}</button></p> }
          @if (d.canConfirm) {
            <form class="fin-ask" id="fin-confirm" (submit)="$event.preventDefault(); confirm()">
              <pj-field label="Date the bank credited it"><input class="pj-input" type="date" name="creditDate" [min]="d.depositDate" [max]="today" [(ngModel)]="creditDate" /></pj-field>
              <pj-field label="Amount credited (₹)"><input class="pj-input fin-amount" type="number" step="0.01" min="0" name="amount" [(ngModel)]="amount" /></pj-field>
              <pj-field label="Remark" hint="Needed if the amount differs from what was deposited" [optional]="true">
                <input class="pj-input" name="remark" maxlength="500" [(ngModel)]="remark" />
              </pj-field>
            </form>
          } @else if (d.status === 'SUBMITTED') {
            <p class="fin-note">Someone other than the person who prepared it confirms it, usually the accounts officer.</p>
          }
        </div>
      }
      <div pjPanelFoot class="fin-foot">
        @if (current()?.canConfirm) { <button type="submit" form="fin-confirm" class="pj-btn pj-btn-main" [disabled]="busy()">Confirm the bank credit</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinDepositConfirmComponent {
  readonly open = input(false);
  readonly deposit = input<FinBankDeposit | null>(null);
  readonly closed = output<void>();
  readonly changed = output<void>();
  readonly voucher = output<string>();

  private fin = inject(FinService);
  readonly current = signal<FinBankDeposit | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly justDone = signal(false);
  readonly today = todayIso();
  creditDate = todayIso();
  amount = 0;
  remark = '';
  tag = depositTag;
  money = moneyExact;

  readonly rows = computed<PjSummaryRow[]>(() => {
    const d = this.current();
    if (!d) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Deposited', value: moneyExact(d.total) }, { label: 'Cash', value: moneyExact(d.cash) }, { label: 'Cheques and drafts', value: moneyExact(d.instruments) },
      { label: 'Bank', value: d.bankName }, { label: 'Challan', value: d.challanNo, mono: true }, { label: 'Date', value: day(d.depositDate) },
      { label: 'Day closings', value: String(d.closes) }, { label: 'Prepared by', value: who(d.preparedBy) },
    ];
    if (d.variance) rows.push({ label: 'Differs from counted', value: moneyExact(d.variance) });
    if (d.creditDate) rows.push({ label: 'Credited', value: `${moneyExact(d.credited)} on ${day(d.creditDate)}` });
    if (d.confirmedBy) rows.push({ label: 'Confirmed by', value: who(d.confirmedBy) });
    if (d.remark) rows.push({ label: 'Remark', value: d.remark });
    return rows;
  });

  constructor() {
    effect(() => {
      const d = this.deposit();
      const open = this.open();
      untracked(() => {
        if (!open || !d) return;
        this.current.set(d);
        this.justDone.set(false);
        this.problem.set('');
        this.creditDate = todayIso();
        this.amount = d.total;
        this.remark = '';
      });
    });
  }

  confirm(): void {
    const d = this.current()!;
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<FinBankDeposit & { problems: string[] }>(`/banking/deposits/${d.module}/${d.id}/confirm`,
      { creditDate: this.creditDate, creditedAmount: this.amount, remark: this.remark.trim() || null }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.current.set(r);
        this.justDone.set(true);
        if (r.problems?.length) this.problem.set(r.problems.join(' '));
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
