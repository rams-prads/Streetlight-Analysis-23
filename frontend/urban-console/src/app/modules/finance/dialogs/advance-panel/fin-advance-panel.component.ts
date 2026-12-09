import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinAdvance, FinHead } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, PjSummaryRow, SidePanelComponent, SkeletonComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';
import { advanceTag, day, errorText, todayIso, who } from '../../fin-utils';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';

/** One advance: approving it, what has come back, and receiving money back. */
@Component({
  selector: 'app-fin-advance-panel',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, SummaryListComponent, TagComponent, FieldComponent, SkeletonComponent, ConfirmationComponent, FinHeadPickerComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="advance()?.number || 'Advance'" (closed)="closed.emit()">
      @if (advance(); as a) { <pj-tag pjPanelTag [tone]="tag(a.state).tone">{{ tag(a.state).text }}</pj-tag> }
      @if (!advance()) {
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> } @else { <div aria-busy="true"><pj-skeleton shape="block" height="12rem" /></div> }
      } @else if (advance(); as a) {
        <div class="fin-panel">
          @if (sent()) {
            <pj-confirmation heading="Sent for approval" refLabel="Voucher draft" [reference]="sent()"><p>The money counts as returned once someone else approves it.</p></pj-confirmation>
          }
          @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
          @if (a.blocker) { <p class="fin-note">{{ a.blocker }}</p> }
          <pj-summary-list [rows]="rows()" />
          @if (a.payment) {
            <p class="fin-note">Payment order {{ a.payment.number }}: {{ a.payment.status === 'PAID' ? 'paid on ' + date(a.payment.paidOn) + ', bank reference ' + a.payment.utr : a.payment.status === 'PENDING' ? 'waiting' : 'not paid' }}</p>
          }
          @if (a.recoveries?.length) {
            <h3 class="fin-subhead">Come back</h3>
            <ul class="fin-panel-lines">
              @for (x of a.recoveries; track $index) {
                <li><div><b>{{ x.from }}</b><span class="fin-note">{{ date(x.date) }} · {{ x.status === 'POSTED' || x.status === 'PASSED' ? 'in the books' : x.status === 'SUBMITTED' ? 'waiting' : x.status.toLowerCase() }}</span>
                    @if (x.voucherId) { <button type="button" class="pj-link" (click)="voucher.emit(x.voucherId)">{{ x.voucherNo }}</button> }</div>
                  <div class="fin-panel-amount">{{ money(x.amount) }}</div></li>
              }
            </ul>
          }
          @if (mode() === 'receive') {
            <form class="fin-ask" id="fin-return" (submit)="$event.preventDefault(); receive()" novalidate>
              <pj-field label="Amount received back (₹)"><input class="pj-input fin-amount" type="number" min="1" step="0.01" name="amount" [(ngModel)]="amount" /></pj-field>
              <pj-field label="Received on"><input class="pj-input" type="date" name="date" [max]="today" [(ngModel)]="receivedOn" /></pj-field>
              <pj-field label="Received into" hint="A cash or bank account"><app-fin-head-picker [head]="cash()" (headChange)="cash.set($event)" [query]="{ cashOnly: true }" /></pj-field>
              <pj-field label="Receipt or challan number" [optional]="true"><input class="pj-input" name="reference" maxlength="80" [(ngModel)]="reference" /></pj-field>
            </form>
          }
          @if (mode() === 'reject') {
            <form class="fin-ask" id="fin-advance-no" (submit)="$event.preventDefault(); decide('reject')" novalidate>
              <pj-field label="Why it is refused"><input class="pj-input" name="reason" maxlength="500" [(ngModel)]="reason" /></pj-field>
            </form>
          }
        </div>
      }
      <div pjPanelFoot class="fin-foot">
        @if (mode() === 'receive') {
          <button type="submit" form="fin-return" class="pj-btn pj-btn-main" [disabled]="busy()">Send for approval</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="mode.set('')">Go back</button>
        } @else if (mode() === 'reject') {
          <button type="submit" form="fin-advance-no" class="pj-btn pj-btn-main" [disabled]="busy()">Refuse</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="mode.set('')">Go back</button>
        } @else {
          @if (advance()?.can?.approve) { <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="decide('approve')">Approve</button> }
          @if (advance()?.can?.reject) { <button type="button" class="pj-btn pj-btn-secondary" (click)="reason = ''; mode.set('reject')">Refuse</button> }
          @if (advance()?.can?.receive) { <button type="button" class="pj-btn pj-btn-secondary" (click)="startReceive()">Receive money back</button> }
          <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class FinAdvancePanelComponent {
  readonly advanceId = input('');
  readonly open = input(false);
  readonly closed = output<void>();
  readonly changed = output<void>();
  readonly voucher = output<string>();

  private fin = inject(FinService);
  readonly advance = signal<FinAdvance | null>(null);
  readonly problem = signal('');
  readonly busy = signal(false);
  readonly mode = signal('');
  readonly sent = signal('');
  readonly cash = signal<FinHead | null>(null);
  readonly today = todayIso();
  amount = 0;
  receivedOn = todayIso();
  reference = '';
  reason = '';
  tag = advanceTag;
  money = moneyExact;
  date = day;

  readonly rows = computed<PjSummaryRow[]>(() => {
    const a = this.advance();
    if (!a) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Still to come back', value: moneyExact(a.outstanding) }, { label: 'Amount', value: moneyExact(a.amount) }, { label: 'Paid out', value: moneyExact(a.paid) },
      { label: 'Come back', value: moneyExact(a.recovered) }, { label: 'To', value: a.vendorName }, { label: 'Kind', value: a.kindName }, { label: 'For', value: a.purpose },
      { label: 'Account', value: `${a.accountCode} ${a.accountName} · ${a.fundCode}` },
    ];
    if (a.recoveryPercent) rows.push({ label: 'Taken from bills', value: `${a.recoveryPercent}% of each bill` });
    if (a.dueDate) rows.push({ label: 'Due back by', value: day(a.dueDate) + (a.overdue ? ' (overdue)' : '') });
    if (a.waiting) rows.push({ label: 'Return waiting', value: moneyExact(a.waiting) });
    rows.push({ label: 'Asked by', value: who(a.requestedBy) });
    if (a.decidedBy) rows.push({ label: 'Decided by', value: who(a.decidedBy) });
    if (a.remark) rows.push({ label: 'Remark', value: a.remark });
    return rows;
  });

  constructor() {
    effect(() => {
      const id = this.advanceId();
      const open = this.open();
      untracked(() => {
        if (!open || !id) return;
        this.advance.set(null);
        this.mode.set('');
        this.sent.set('');
        this.problem.set('');
        this.fin.get<FinAdvance>(`/advances/${id}`).subscribe({ next: (a) => this.advance.set(a), error: (e) => this.problem.set(errorText(e)) });
      });
    });
  }

  private act(path: string, body: any, after?: (a: FinAdvance) => void): void {
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<FinAdvance>(`/advances/${this.advanceId()}/${path}`, body).subscribe({
      next: (a) => {
        this.busy.set(false);
        this.mode.set('');
        this.advance.set(a);
        after?.(a);
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }

  decide(what: 'approve' | 'reject'): void {
    if (what === 'reject' && this.reason.trim().length < 5) {
      this.problem.set('Say why.');
      return;
    }
    this.act(what, what === 'reject' ? { reason: this.reason } : {});
  }

  startReceive(): void {
    const a = this.advance()!;
    this.amount = Math.round((a.outstanding - a.waiting) * 100) / 100;
    this.receivedOn = todayIso();
    this.reference = '';
    this.cash.set(null);
    this.sent.set('');
    this.problem.set('');
    this.mode.set('receive');
  }

  receive(): void {
    if (!this.amount || !this.cash()) {
      this.problem.set('Give the amount and the account that received it.');
      return;
    }
    this.act('returns', { amount: this.amount, receivedOn: this.receivedOn, moneyHeadId: this.cash()!.id, reference: this.reference || null },
      (a) => this.sent.set(a.recoveries?.[a.recoveries.length - 1]?.voucherNo || ''));
  }
}
