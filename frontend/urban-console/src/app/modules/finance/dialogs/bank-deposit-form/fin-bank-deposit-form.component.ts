import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinBankAccount, FinBankDeposit, FinClose, FinModuleCode } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { ConfirmationComponent, FieldComponent, PjPage, SidePanelComponent } from '../../../../shared/ui';
import { errorText, todayIso } from '../../fin-utils';

/** Takes the chosen counted closings to the bank (FIN-F10): the account, the challan and what is handed over. */
@Component({
  selector: 'app-fin-bank-deposit-form',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, ConfirmationComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Prepare a bank deposit" (closed)="closed.emit()">
      @if (saved(); as d) {
        <pj-confirmation heading="Deposit prepared" refLabel="Deposit number" [reference]="d.remittanceNo">
          <p>{{ money(d.total) }} to {{ d.bankName }}, challan {{ d.challanNo }}.</p>
          <p>It moves into the bank account when someone else confirms the bank has credited it.</p>
        </pj-confirmation>
      } @else {
        <form class="pj-form-stack" id="fin-bank-deposit" (submit)="$event.preventDefault(); save()" novalidate>
          @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
          <p>{{ closes().length }} {{ closes().length === 1 ? 'closing' : 'closings' }} · cash counted <b>{{ money(counted().cash) }}</b>, cheques <b>{{ money(counted().cheques) }}</b></p>
          <pj-field label="Bank account">
            <select class="pj-input" name="bank" [(ngModel)]="form.bankAccountId">
              @for (b of banks(); track b.id) { <option [value]="b.id">{{ b.label }}</option> }
            </select>
          </pj-field>
          <pj-field label="Date taken to the bank"><input class="pj-input" type="date" name="date" [max]="today" [(ngModel)]="form.depositDate" /></pj-field>
          <pj-field label="Challan or pay-in slip number"><input class="pj-input" name="challan" maxlength="60" [(ngModel)]="form.challanNo" autocomplete="off" /></pj-field>
          <pj-field label="Cash deposited (₹)"><input class="pj-input fin-amount" type="number" min="0" step="0.01" name="cash" [(ngModel)]="form.depositedCash" /></pj-field>
          <pj-field label="Cheques and drafts deposited (₹)"><input class="pj-input fin-amount" type="number" min="0" step="0.01" name="cheques" [(ngModel)]="form.depositedCheques" /></pj-field>
          <pj-field label="Remark" hint="Needed if the amounts differ from what was counted" [optional]="true">
            <textarea class="pj-input" name="remark" rows="2" maxlength="500" [(ngModel)]="form.remark"></textarea>
          </pj-field>
        </form>
      }
      <div pjPanelFoot class="fin-foot">
        @if (!saved()) { <button type="submit" form="fin-bank-deposit" class="pj-btn pj-btn-main" [disabled]="busy()">Prepare the deposit</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinBankDepositFormComponent {
  readonly open = input(false);
  readonly module = input<FinModuleCode>('PTX');
  readonly closes = input<FinClose[]>([]);
  readonly closed = output<void>();
  readonly done = output<void>();

  private fin = inject(FinService);
  readonly banks = signal<FinBankAccount[]>([]);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly saved = signal<FinBankDeposit | null>(null);
  readonly today = todayIso();
  form = this.blank();
  money = moneyExact;

  readonly counted = computed(() => ({
    cash: this.closes().reduce((s, c) => s + Math.round(c.cash * 100), 0) / 100,
    cheques: this.closes().reduce((s, c) => s + Math.round(c.cheques * 100), 0) / 100,
  }));

  constructor() {
    effect(() => {
      if (!this.open()) return;
      untracked(() => {
        this.saved.set(null);
        this.problem.set('');
        this.form = { ...this.blank(), depositedCash: this.counted().cash, depositedCheques: this.counted().cheques };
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

  private blank() {
    return { bankAccountId: '', depositDate: todayIso(), challanNo: '', depositedCash: 0, depositedCheques: 0, remark: '' };
  }

  save(): void {
    if (!this.form.bankAccountId || this.form.challanNo.trim().length < 2) {
      this.problem.set('Choose the bank account and give the challan number.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<FinBankDeposit>('/banking/deposits', {
      ...this.form, challanNo: this.form.challanNo.trim(), remark: this.form.remark.trim() || null,
      module: this.module(), closeIds: this.closes().map((c) => c.id),
    }).subscribe({
      next: (d) => {
        this.busy.set(false);
        this.saved.set(d);
        this.done.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
