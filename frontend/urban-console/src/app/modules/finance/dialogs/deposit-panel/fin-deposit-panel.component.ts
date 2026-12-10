import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinAccess, FinCodeName, FinDeposit, FinHead } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, PjSummaryRow, SidePanelComponent, SkeletonComponent, SummaryListComponent, TagComponent } from '../../../../shared/ui';
import { day, errorText, todayIso } from '../../fin-utils';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';

export function heldTag(status: string): { tone: 'done' | 'pending' | 'neutral'; text: string } {
  if (status === 'HELD') return { tone: 'done', text: 'Held' };
  if (status === 'AWAITING') return { tone: 'pending', text: 'Waiting for approval' };
  return { tone: 'neutral', text: status === 'CLOSED' ? 'Released' : 'Cancelled' };
}

/** One deposit: what is held, what has been given back or forfeited, and releasing more (each as a voucher for approval). */
@Component({
  selector: 'app-fin-deposit-panel',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, SummaryListComponent, TagComponent, FieldComponent, SkeletonComponent, ConfirmationComponent,
    FinHeadPickerComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="deposit()?.depositNo || 'Deposit'" (closed)="closed.emit()">
      @if (deposit(); as d) { <pj-tag pjPanelTag [tone]="tag(d.status).tone">{{ tag(d.status).text }}</pj-tag> }
      @if (!deposit()) {
        <div aria-busy="true"><pj-skeleton shape="block" height="12rem" /></div>
      } @else if (deposit(); as d) {
        <div class="fin-panel">
          @if (sent()) {
            <pj-confirmation heading="Sent for approval" refLabel="Voucher draft" [reference]="sent()">
              <p>It counts once someone else approves it.</p>
            </pj-confirmation>
          }
          @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
          <pj-summary-list [rows]="rows()" />
          <p><button type="button" class="pj-link" (click)="voucher.emit(d.receiptVoucherId)">Receipt voucher {{ d.receiptVoucherNo }}</button></p>
          @if (d.entries?.length) {
            <h3 class="fin-subhead">Given back and forfeited</h3>
            <ul class="fin-panel-lines">
              @for (e of d.entries; track $index) {
                <li>
                  <div><b>{{ e.kind === 'REFUND' ? 'Refund' : 'Forfeiture' }}</b>
                    <span class="fin-note">{{ date(e.date) }} · {{ e.reason }} · {{ e.reversed ? 'reversed' : e.voucherStatus === 'POSTED' ? 'approved' : e.voucherStatus === 'SUBMITTED' ? 'waiting for approval' : e.voucherStatus.toLowerCase() }}</span>
                    <button type="button" class="pj-link" (click)="voucher.emit(e.voucherId)">{{ e.voucherNo }}</button></div>
                  <div class="fin-panel-amount">{{ money(e.amount) }}</div>
                </li>
              }
            </ul>
          }
          @if (releasing()) {
            <form class="fin-ask" id="fin-release" (submit)="$event.preventDefault(); save()" novalidate>
              <fieldset class="pj-choices">
                <legend>What happens to the money</legend>
                <label class="pj-choice"><input type="radio" name="kind" value="REFUND" [(ngModel)]="form.kind" (ngModelChange)="account.set(null)" /><span>Refund it</span></label>
                <label class="pj-choice"><input type="radio" name="kind" value="FORFEIT" [(ngModel)]="form.kind" (ngModelChange)="account.set(null)" /><span>Forfeit it as income</span></label>
              </fieldset>
              <pj-field label="Amount (₹)"><input class="pj-input fin-amount" type="number" min="1" step="0.01" name="amount" [(ngModel)]="form.amount" /></pj-field>
              <pj-field label="Date"><input class="pj-input" type="date" name="date" [min]="d.receivedOn" [max]="today" [(ngModel)]="form.entryDate" /></pj-field>
              <pj-field [label]="form.kind === 'REFUND' ? 'Paid from' : 'Income account'">
                @for (k of [form.kind]; track k) {
                  <app-fin-head-picker [head]="account()" (headChange)="account.set($event)" [query]="k === 'REFUND' ? { cashOnly: true } : { headType: 'INCOME' }" />
                }
              </pj-field>
              <pj-field label="Function">
                <select class="pj-input" name="function" [(ngModel)]="form.functionId">@for (f of functions(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select>
              </pj-field>
              <pj-field label="Why"><input class="pj-input" name="reason" maxlength="300" [(ngModel)]="form.reason" /></pj-field>
            </form>
          }
        </div>
      }
      <div pjPanelFoot class="fin-foot">
        @if (releasing()) {
          <button type="submit" form="fin-release" class="pj-btn pj-btn-main" [disabled]="busy()">Send for approval</button>
          <button type="button" class="pj-btn pj-btn-secondary" (click)="releasing.set(false)">Go back</button>
        } @else {
          @if (canRelease()) { <button type="button" class="pj-btn pj-btn-main" (click)="startRelease()">Release money</button> }
          <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
        }
      </div>
    </pj-side-panel>
  `,
})
export class FinDepositPanelComponent {
  readonly access = input.required<FinAccess>();
  readonly depositId = input('');
  readonly open = input(false);
  readonly closed = output<void>();
  readonly changed = output<void>();
  readonly voucher = output<string>();

  private fin = inject(FinService);
  readonly deposit = signal<FinDeposit | null>(null);
  readonly functions = signal<FinCodeName[]>([]);
  readonly account = signal<FinHead | null>(null);
  readonly releasing = signal(false);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly sent = signal('');
  readonly today = todayIso();
  form = { kind: 'REFUND', amount: 0, entryDate: todayIso(), reason: '', functionId: '' };
  tag = heldTag;
  money = moneyExact;
  date = day;

  readonly rows = computed<PjSummaryRow[]>(() => {
    const d = this.deposit();
    if (!d) return [];
    const rows: PjSummaryRow[] = [
      { label: 'Held now', value: moneyExact(d.held) }, { label: 'Received', value: `${moneyExact(d.amount)} on ${day(d.receivedOn)}` },
      { label: 'Kind', value: d.kindName }, { label: 'From', value: d.partyName }, { label: 'For', value: d.purpose },
    ];
    if (d.waiting) rows.push({ label: 'Release waiting for approval', value: moneyExact(d.waiting) });
    if (d.reference) rows.push({ label: 'Reference', value: d.reference });
    return rows;
  });

  readonly canRelease = computed(() => {
    const d = this.deposit();
    return !!d && d.status === 'HELD' && d.held > d.waiting && this.access().permissions.includes('deposits.manage');
  });

  constructor() {
    effect(() => {
      const id = this.depositId();
      const open = this.open();
      untracked(() => {
        if (!open || !id) return;
        this.deposit.set(null);
        this.releasing.set(false);
        this.sent.set('');
        this.problem.set('');
        this.load(id);
      });
    });
  }

  private load(id: string): void {
    this.fin.get<FinDeposit>(`/deposits/${id}`).subscribe({ next: (d) => this.deposit.set(d), error: (e) => this.problem.set(errorText(e)) });
  }

  startRelease(): void {
    const d = this.deposit()!;
    this.sent.set('');
    this.problem.set('');
    this.account.set(null);
    this.form = { kind: 'REFUND', amount: Math.round((d.held - d.waiting) * 100) / 100, entryDate: todayIso(), reason: '', functionId: '' };
    this.fin.functions().subscribe((f) => {
      this.functions.set(f);
      this.form.functionId = f[0]?.id || '';
    });
    this.releasing.set(true);
  }

  save(): void {
    if (!this.account() || this.form.reason.trim().length < 5 || !this.form.amount) {
      this.problem.set('Give the amount, the account and why.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<FinDeposit>(`/deposits/${this.depositId()}/entries`, { ...this.form, accountHeadId: this.account()!.id }).subscribe({
      next: (d) => {
        this.busy.set(false);
        this.releasing.set(false);
        this.deposit.set(d);
        this.sent.set(d.entries?.[d.entries.length - 1]?.voucherNo || '');
        this.changed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
