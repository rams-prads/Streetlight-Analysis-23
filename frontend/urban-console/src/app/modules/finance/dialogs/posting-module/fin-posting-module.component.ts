import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { forkJoin } from 'rxjs';
import { map } from 'rxjs/operators';
import { FinBankAccount, FinCodeName, FinPostingModule, FinPostingSetup } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, PjPage, SidePanelComponent } from '../../../../shared/ui';
import { errorText, todayIso } from '../../fin-utils';

/** The starting date, or one module's fund, function and bank accounts. */
@Component({
  selector: 'app-fin-posting-module',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="module() ? module()!.name + ' postings' : 'Starting date'" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-posting" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        @if (!module()) {
          <pj-field label="Post module money from" hint="Earlier records come in with the opening balances. It cannot change once anything has posted.">
            <input class="pj-input" type="date" name="begin" [max]="today" [(ngModel)]="beginDate" />
          </pj-field>
        } @else {
          <pj-field label="Fund"><select class="pj-input" name="fund" [(ngModel)]="form.fundId">@for (f of funds(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select></pj-field>
          <pj-field label="Function"><select class="pj-input" name="function" [(ngModel)]="form.functionId">@for (f of functions(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select></pj-field>
          <pj-field label="Counter deposits go to" hint="Used for deposits prepared in the module itself">
            <select class="pj-input" name="remit" [(ngModel)]="form.remittanceBankId">@for (b of banks(); track b.id) { <option [value]="b.id">{{ b.label }}</option> }</select>
          </pj-field>
          <pj-field label="Online settlements go to">
            <select class="pj-input" name="online" [(ngModel)]="form.onlineBankId">@for (b of banks(); track b.id) { <option [value]="b.id">{{ b.label }}</option> }</select>
          </pj-field>
        }
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-posting" class="pj-btn pj-btn-main" [disabled]="busy()">Save</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinPostingModuleComponent {
  readonly open = input(false);
  readonly module = input<FinPostingModule | null>(null);
  readonly setup = input<FinPostingSetup | null>(null);
  readonly closed = output<void>();
  readonly saved = output<void>();

  private fin = inject(FinService);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly funds = signal<FinCodeName[]>([]);
  readonly functions = signal<FinCodeName[]>([]);
  readonly banks = signal<FinBankAccount[]>([]);
  readonly today = todayIso();
  beginDate = '';
  form = { fundId: '', functionId: '', remittanceBankId: '', onlineBankId: '' };

  constructor() {
    effect(() => {
      const m = this.module();
      const open = this.open();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        this.beginDate = this.setup()?.beginDate || '';
        if (!m) return;
        this.form = { fundId: m.fundId || '', functionId: m.functionId || '', remittanceBankId: m.remittanceBankId || '', onlineBankId: m.onlineBankId || '' };
        forkJoin({
          funds: this.fin.funds(), functions: this.fin.functions(),
          banks: this.fin.get<PjPage<FinBankAccount>>('/bank-accounts', { activeOnly: true, limit: 100 }).pipe(map((p) => p.items)),
        }).subscribe({
          next: (r) => {
            this.funds.set(r.funds);
            this.functions.set(r.functions);
            this.banks.set(r.banks);
            this.form.fundId ||= r.funds[0]?.id || '';
            this.form.functionId ||= r.functions[0]?.id || '';
            this.form.remittanceBankId ||= r.banks[0]?.id || '';
            this.form.onlineBankId ||= r.banks[0]?.id || '';
          },
          error: (e) => this.problem.set(errorText(e)),
        });
      });
    });
  }

  save(): void {
    const m = this.module();
    if (!m && !this.beginDate) {
      this.problem.set('Choose the date.');
      return;
    }
    const body = m
      ? { module: m.code, ...this.form, remittanceBankId: this.form.remittanceBankId || null, onlineBankId: this.form.onlineBankId || null }
      : { beginDate: this.beginDate };
    this.busy.set(true);
    this.problem.set('');
    this.fin.put('/postings/setup', body).subscribe({
      next: () => {
        this.busy.set(false);
        this.saved.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
