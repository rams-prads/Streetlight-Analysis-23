import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { forkJoin } from 'rxjs';
import { FinCodeName, FinCommitment, FinHead, FinVendor } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText, todayIso } from '../../fin-utils';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';
import { FinVendorPickerComponent } from '../vendor-picker/fin-vendor-picker.component';

/** Records a work order, purchase order or sanction, which sets budget aside at once. */
@Component({
  selector: 'app-fin-commitment-form',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, FinHeadPickerComponent, FinVendorPickerComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Record an order" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-commitment" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <pj-field label="Kind">
          <select class="pj-input" name="kind" [(ngModel)]="form.kind">
            <option value="WORK_ORDER">Work order</option><option value="PURCHASE_ORDER">Purchase order</option><option value="SANCTION">Sanction</option>
          </select>
        </pj-field>
        <pj-field label="Order or sanction number"><input class="pj-input" name="reference" maxlength="80" [(ngModel)]="form.reference" /></pj-field>
        <pj-field label="Payee"><app-fin-vendor-picker [vendor]="vendor()" (vendorChange)="vendor.set($event)" /></pj-field>
        <pj-field label="Fund"><select class="pj-input" name="fund" [(ngModel)]="form.fundId">@for (f of funds(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select></pj-field>
        <pj-field label="Charged to" hint="An expenditure or capital account"><app-fin-head-picker [head]="head()" (headChange)="head.set($event)" [query]="{ spendable: true }" /></pj-field>
        <pj-field label="Function"><select class="pj-input" name="function" [(ngModel)]="form.functionId">@for (f of functions(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select></pj-field>
        <pj-field label="Value of the order (₹)"><input class="pj-input fin-amount" type="number" min="1" step="0.01" name="amount" [(ngModel)]="form.amount" /></pj-field>
        <pj-field label="Date of the order"><input class="pj-input" type="date" name="date" [max]="today" [(ngModel)]="form.orderDate" /></pj-field>
        <pj-field label="What it is for"><input class="pj-input" name="description" maxlength="500" [(ngModel)]="form.description" /></pj-field>
        <pj-field label="If it is beyond the budget, why" [optional]="true" hint="Only where the city lets the commissioner allow it">
          <input class="pj-input" name="over" maxlength="500" [(ngModel)]="form.overBudgetReason" />
        </pj-field>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-commitment" class="pj-btn pj-btn-main" [disabled]="busy()">Set the budget aside</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinCommitmentFormComponent {
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<FinCommitment>();

  private fin = inject(FinService);
  readonly funds = signal<FinCodeName[]>([]);
  readonly functions = signal<FinCodeName[]>([]);
  readonly head = signal<FinHead | null>(null);
  readonly vendor = signal<FinVendor | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly today = todayIso();
  form = this.blank();

  constructor() {
    effect(() => {
      if (!this.open()) return;
      untracked(() => {
        this.form = this.blank();
        this.head.set(null);
        this.vendor.set(null);
        this.problem.set('');
        forkJoin({ funds: this.fin.funds(), functions: this.fin.functions() }).subscribe({
          next: (r) => {
            this.funds.set(r.funds);
            this.functions.set(r.functions);
            this.form.fundId = r.funds[0]?.id || '';
            this.form.functionId = r.functions[0]?.id || '';
          },
          error: (e) => this.problem.set(errorText(e)),
        });
      });
    });
  }

  private blank() {
    return { kind: 'WORK_ORDER', reference: '', fundId: '', functionId: '', amount: null as number | null, orderDate: todayIso(), description: '', overBudgetReason: '' };
  }

  save(): void {
    if (!this.vendor() || !this.head() || !this.form.amount || this.form.reference.trim().length < 2 || this.form.description.trim().length < 5) {
      this.problem.set('Give the order number, payee, account, value and what it is for.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<FinCommitment>('/commitments', {
      ...this.form, overBudgetReason: this.form.overBudgetReason || null, vendorId: this.vendor()!.id, accountHeadId: this.head()!.id,
    }).subscribe({
      next: (c) => {
        this.busy.set(false);
        this.saved.emit(c);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
