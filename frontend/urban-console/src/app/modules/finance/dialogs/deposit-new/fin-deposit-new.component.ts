import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { forkJoin } from 'rxjs';
import { FinCodeName, FinDeposit, FinDepositKind, FinHead } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText, todayIso } from '../../fin-utils';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';

/** Records an earnest money, security or retention deposit received: a receipt voucher someone else approves. */
@Component({
  selector: 'app-fin-deposit-new',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, FinHeadPickerComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Record a deposit received" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-deposit-new" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <pj-field label="Kind">
          <select class="pj-input" name="kind" [(ngModel)]="form.kind">
            @for (k of kinds; track k.value) { <option [value]="k.value">{{ k.label }}</option> }
          </select>
        </pj-field>
        <pj-field label="Received from"><input class="pj-input" name="party" maxlength="150" [(ngModel)]="form.partyName" autocomplete="off" /></pj-field>
        <pj-field label="What it is for"><input class="pj-input" name="purpose" maxlength="300" [(ngModel)]="form.purpose" autocomplete="off" /></pj-field>
        <pj-field label="Amount (₹)"><input class="pj-input fin-amount" type="number" min="1" step="0.01" name="amount" [(ngModel)]="form.amount" /></pj-field>
        <pj-field label="Received on"><input class="pj-input" type="date" [max]="today" name="date" [(ngModel)]="form.receivedOn" /></pj-field>
        <pj-field label="Money received into" hint="A cash or bank account">
          <app-fin-head-picker [head]="moneyHead()" (headChange)="moneyHead.set($event)" [query]="{ cashOnly: true }" />
        </pj-field>
        <pj-field label="Deposit account">
          <select class="pj-input" name="liability" [(ngModel)]="form.liabilityHeadId">@for (h of liabilities(); track h.id) { <option [value]="h.id">{{ h.name }}</option> }</select>
        </pj-field>
        <pj-field label="Fund">
          <select class="pj-input" name="fund" [(ngModel)]="form.fundId">@for (f of funds(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select>
        </pj-field>
        <pj-field label="Function">
          <select class="pj-input" name="function" [(ngModel)]="form.functionId">@for (f of functions(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select>
        </pj-field>
        <pj-field label="Tender, order or file number" [optional]="true"><input class="pj-input" name="reference" maxlength="80" [(ngModel)]="form.reference" /></pj-field>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-deposit-new" class="pj-btn pj-btn-main" [disabled]="busy()">Send for approval</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinDepositNewComponent {
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<FinDeposit>();

  private fin = inject(FinService);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly funds = signal<FinCodeName[]>([]);
  readonly functions = signal<FinCodeName[]>([]);
  readonly liabilities = signal<FinHead[]>([]);
  readonly moneyHead = signal<FinHead | null>(null);
  readonly today = todayIso();
  readonly kinds = [
    { value: 'EARNEST', label: 'Earnest money' }, { value: 'SECURITY', label: 'Security deposit' }, { value: 'RETENTION', label: 'Retention money' },
    { value: 'OTHER', label: 'Other deposit' },
  ];
  form = this.blank();

  constructor() {
    effect(() => {
      if (!this.open()) return;
      untracked(() => {
        this.form = this.blank();
        this.moneyHead.set(null);
        this.problem.set('');
        forkJoin({ funds: this.fin.funds(), functions: this.fin.functions(), liabilities: this.fin.findHeads('', { kind: 'DEPOSIT', notModuleHeld: true }, 100) }).subscribe({
          next: (r) => {
            this.funds.set(r.funds);
            this.functions.set(r.functions);
            this.liabilities.set(r.liabilities);
            this.form.fundId = r.funds[0]?.id || '';
            this.form.functionId = r.functions[0]?.id || '';
            this.form.liabilityHeadId = r.liabilities[r.liabilities.length - 1]?.id || '';
          },
          error: (e) => this.problem.set(errorText(e)),
        });
      });
    });
  }

  private blank() {
    return { kind: 'EARNEST' as FinDepositKind, partyName: '', purpose: '', amount: null as number | null, receivedOn: todayIso(), liabilityHeadId: '',
      fundId: '', functionId: '', reference: '' };
  }

  save(): void {
    const f = this.form;
    if (f.partyName.trim().length < 3 || f.purpose.trim().length < 5 || !f.amount || !this.moneyHead()) {
      this.problem.set('Give who paid, what it is for, the amount and the account that received it.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<FinDeposit>('/deposits', { ...f, reference: f.reference.trim() || null, moneyHeadId: this.moneyHead()!.id }).subscribe({
      next: (d) => {
        this.busy.set(false);
        this.saved.emit(d);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
