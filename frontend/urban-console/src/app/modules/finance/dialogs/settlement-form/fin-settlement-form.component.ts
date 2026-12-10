import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinBankAccount, FinModuleCode } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, PjPage, SidePanelComponent } from '../../../../shared/ui';
import { errorText, todayIso } from '../../fin-utils';

/** Records that the payment gateway paid online collections into the bank; it enters the books when someone else approves it. */
@Component({
  selector: 'app-fin-settlement-form',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, ConfirmationComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Record a settlement" (closed)="closed.emit()">
      @if (saved(); as s) {
        <pj-confirmation heading="Sent for approval" refLabel="Draft number" [reference]="s.draftNo">
          <p>{{ money(s.amount) }} for {{ s.receipts }} {{ s.receipts === 1 ? 'receipt' : 'receipts' }}.</p>
        </pj-confirmation>
      } @else {
        <form class="pj-form-stack" id="fin-settlement" (submit)="$event.preventDefault(); save()" novalidate>
          @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
          <p>Receipts up to the chosen date: <b>{{ money(amount()) }}</b></p>
          <pj-field label="Bank account that received it">
            <select class="pj-input" name="bank" [(ngModel)]="form.bankAccountId">@for (b of banks(); track b.id) { <option [value]="b.id">{{ b.label }}</option> }</select>
          </pj-field>
          <pj-field label="Settlement date"><input class="pj-input" type="date" name="date" [max]="today" [(ngModel)]="form.settlementDate" /></pj-field>
          <pj-field label="Bank reference (UTR)"><input class="pj-input" name="ref" maxlength="60" [(ngModel)]="form.bankReference" autocomplete="off" /></pj-field>
          <pj-field label="Amount settled (₹)" hint="Must equal the receipts; gateway charges are a separate voucher">
            <input class="pj-input fin-amount" type="number" step="0.01" min="0" name="amount" [(ngModel)]="form.amount" />
          </pj-field>
        </form>
      }
      <div pjPanelFoot class="fin-foot">
        @if (!saved()) { <button type="submit" form="fin-settlement" class="pj-btn pj-btn-main" [disabled]="busy()">Send for approval</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinSettlementFormComponent {
  readonly open = input(false);
  readonly module = input<FinModuleCode>('PTX');
  readonly upto = input<string>('');
  readonly amount = input(0);
  readonly closed = output<void>();
  readonly done = output<void>();

  private fin = inject(FinService);
  readonly banks = signal<FinBankAccount[]>([]);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly saved = signal<{ draftNo: string; amount: number; receipts: number } | null>(null);
  readonly today = todayIso();
  form = { bankAccountId: '', settlementDate: todayIso(), bankReference: '', amount: 0 };
  money = moneyExact;

  constructor() {
    effect(() => {
      if (!this.open()) return;
      untracked(() => {
        this.saved.set(null);
        this.problem.set('');
        this.form = { bankAccountId: '', settlementDate: todayIso(), bankReference: '', amount: this.amount() };
        this.fin.get<PjPage<FinBankAccount>>('/bank-accounts', { activeOnly: true, limit: 100 }).subscribe({
          next: (p) => {
            this.banks.set(p.items);
            this.form.bankAccountId = p.items[0]?.id || '';
          },
          error: (e) => this.problem.set(errorText(e)),
        });
      });
    });
  }

  save(): void {
    if (!this.form.bankAccountId || this.form.bankReference.trim().length < 3) {
      this.problem.set('Choose the bank account and give the bank reference.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<{ draftNo: string; amount: number; receipts: number }>('/banking/settlements',
      { ...this.form, bankReference: this.form.bankReference.trim(), module: this.module(), upto: this.upto() || todayIso() }).subscribe({
      next: (s) => {
        this.busy.set(false);
        this.saved.set(s);
        this.done.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
