import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinBankAccount, FinCodeName, FinHead } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, PjSummaryRow, SidePanelComponent, SummaryListComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';

/** Adds or changes one of the city's bank accounts. The full number is kept; lists show only its last four digits. */
@Component({
  selector: 'app-fin-bank-form',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, SummaryListComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="account() ? account()!.bankName : 'Add a bank account'" (closed)="closed.emit()">
      @if (account() && !canEdit()) {
        <pj-summary-list [rows]="rows()" />
      } @else {
        <form class="pj-form-stack" id="fin-bank" (submit)="$event.preventDefault(); save()" novalidate>
          @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
          <pj-field label="Ledger account" hint="Accounts marked as bank accounts in the chart">
            <select class="pj-input" name="head" [(ngModel)]="form.accountHeadId">@for (h of heads(); track h.id) { <option [value]="h.id">{{ h.code }} · {{ h.name }}</option> }</select>
          </pj-field>
          <pj-field label="Fund">
            <select class="pj-input" name="fund" [(ngModel)]="form.fundId">@for (f of funds(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select>
          </pj-field>
          <pj-field label="Bank"><input class="pj-input" name="bankName" maxlength="120" [(ngModel)]="form.bankName" /></pj-field>
          <pj-field label="Branch" [optional]="true"><input class="pj-input" name="branch" maxlength="120" [(ngModel)]="form.branch" /></pj-field>
          <pj-field label="Account number" [hint]="account() ? 'Type the full number again to save changes' : ''">
            <input class="pj-input" name="number" inputmode="numeric" maxlength="30" autocomplete="off" [(ngModel)]="form.accountNumber" />
          </pj-field>
          <pj-field label="IFSC"><input class="pj-input short" name="ifsc" maxlength="11" autocomplete="off" [(ngModel)]="form.ifsc" /></pj-field>
          @if (account()) { <label class="pj-choice"><input type="checkbox" name="active" [(ngModel)]="form.isActive" /><span>In use</span></label> }
        </form>
      }
      <div pjPanelFoot class="fin-foot">
        @if (canEdit()) { <button type="submit" form="fin-bank" class="pj-btn pj-btn-main" [disabled]="busy()">{{ account() ? 'Save the changes' : 'Add the account' }}</button> }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinBankFormComponent {
  readonly open = input(false);
  readonly account = input<FinBankAccount | null>(null);
  readonly canEdit = input(false);
  readonly closed = output<void>();
  readonly saved = output<FinBankAccount>();

  private fin = inject(FinService);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly heads = signal<FinHead[]>([]);
  readonly funds = signal<FinCodeName[]>([]);
  form = this.blank();

  constructor() {
    effect(() => {
      const a = this.account();
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        this.form = a ? { accountHeadId: a.accountHeadId, fundId: a.fundId, bankName: a.bankName, branch: a.branch || '', accountNumber: '', ifsc: a.ifsc, isActive: a.isActive } : this.blank();
        if (!this.canEdit()) return;
        this.fin.findHeads('', { kind: 'BANK' }, 100).subscribe((h) => {
          this.heads.set(h);
          this.form.accountHeadId ||= h[0]?.id || '';
        });
        this.fin.funds().subscribe((f) => {
          this.funds.set(f);
          this.form.fundId ||= f[0]?.id || '';
        });
      });
    });
  }

  private blank() {
    return { accountHeadId: '', fundId: '', bankName: '', branch: '', accountNumber: '', ifsc: '', isActive: true };
  }

  rows(): PjSummaryRow[] {
    const a = this.account()!;
    return [{ label: 'Ledger account', value: `${a.accountCode} · ${a.accountName}` }, { label: 'Fund', value: a.fundName },
      { label: 'Account number', value: a.accountNumber, mono: true }, { label: 'IFSC', value: a.ifsc, mono: true }, { label: 'Branch', value: a.branch || '' }];
  }

  save(): void {
    const f = this.form;
    if (f.bankName.trim().length < 2 || !/^\d{6,30}$/.test(f.accountNumber.trim()) || !/^[A-Z]{4}0[A-Z0-9]{6}$/.test(f.ifsc.trim().toUpperCase())) {
      this.problem.set('Give the bank, the account number in digits, and an IFSC such as ABCD0123456.');
      return;
    }
    const body = { ...f, bankName: f.bankName.trim(), branch: f.branch.trim() || null, accountNumber: f.accountNumber.trim(), ifsc: f.ifsc.trim().toUpperCase() };
    const a = this.account();
    this.busy.set(true);
    this.problem.set('');
    (a ? this.fin.put<FinBankAccount>(`/bank-accounts/${a.id}`, body) : this.fin.post<FinBankAccount>('/bank-accounts', body)).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.saved.emit(r);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
