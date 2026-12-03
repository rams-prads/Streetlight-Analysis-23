import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { forkJoin } from 'rxjs';
import { FinAdvance, FinAdvanceKind, FinCodeName, FinHead, FinVendor } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText, todayIso } from '../../fin-utils';
import { FinVendorPickerComponent } from '../vendor-picker/fin-vendor-picker.component';

/** Asks for an advance or an imprest; someone else approves it and it is paid through a payment order. */
@Component({
  selector: 'app-fin-advance-form',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, FinVendorPickerComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Ask for an advance" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-advance" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <pj-field label="Kind">
          <select class="pj-input" name="kind" [(ngModel)]="form.kind" (ngModelChange)="kindChanged()">
            <option value="MOBILISATION">Mobilisation advance to a contractor</option><option value="SUPPLIER">Advance to a supplier</option>
            <option value="STAFF">Staff advance</option><option value="IMPREST">Imprest</option>
          </select>
        </pj-field>
        <pj-field [label]="forStaff() ? 'Employee' : 'Contractor or supplier'">
          @for (k of [forStaff()]; track k) {
            <app-fin-vendor-picker [vendor]="vendor()" (vendorChange)="vendor.set($event)" [query]="k ? { kind: 'EMPLOYEE' } : {}" />
          }
        </pj-field>
        <pj-field label="Amount (₹)"><input class="pj-input fin-amount" type="number" min="1" step="0.01" name="amount" [(ngModel)]="form.amount" /></pj-field>
        @if (form.kind !== 'IMPREST') {
          <pj-field label="Taken back from each of their bills (%)" hint="0 if it comes back only as money">
            <input class="pj-input fin-amount" type="number" min="0" max="100" step="0.5" name="percent" [(ngModel)]="form.recoveryPercent" />
          </pj-field>
        }
        <pj-field label="What it is for"><input class="pj-input" name="purpose" maxlength="500" [(ngModel)]="form.purpose" /></pj-field>
        <pj-field label="Account"><select class="pj-input" name="head" [(ngModel)]="form.headId">@for (h of heads(); track h.id) { <option [value]="h.id">{{ h.name }}</option> }</select></pj-field>
        <pj-field label="Fund"><select class="pj-input" name="fund" [(ngModel)]="form.fundId">@for (f of funds(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select></pj-field>
        <pj-field label="Function"><select class="pj-input" name="function" [(ngModel)]="form.functionId">@for (f of functions(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select></pj-field>
        <pj-field label="Order or file number" [optional]="true"><input class="pj-input" name="reference" maxlength="80" [(ngModel)]="form.reference" /></pj-field>
        <pj-field label="Due back by" [optional]="true"><input class="pj-input" type="date" name="due" [min]="today" [(ngModel)]="form.dueDate" /></pj-field>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-advance" class="pj-btn pj-btn-main" [disabled]="busy()">Send for approval</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinAdvanceFormComponent {
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<FinAdvance>();

  private fin = inject(FinService);
  readonly funds = signal<FinCodeName[]>([]);
  readonly functions = signal<FinCodeName[]>([]);
  readonly heads = signal<FinHead[]>([]);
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
        this.vendor.set(null);
        this.problem.set('');
        forkJoin({ funds: this.fin.funds(), functions: this.fin.functions(), heads: this.fin.findHeads('', { kind: 'ADVANCE_GIVEN' }, 100) }).subscribe({
          next: (r) => {
            this.funds.set(r.funds);
            this.functions.set(r.functions);
            this.heads.set(r.heads);
            this.form.fundId = r.funds[0]?.id || '';
            this.form.functionId = r.functions[0]?.id || '';
            this.form.headId = r.heads[r.heads.length - 1]?.id || '';
          },
          error: (e) => this.problem.set(errorText(e)),
        });
      });
    });
  }

  private blank() {
    return { kind: 'MOBILISATION' as FinAdvanceKind, amount: null as number | null, recoveryPercent: 0, purpose: '', headId: '', fundId: '', functionId: '', reference: '', dueDate: '' };
  }

  forStaff(): boolean {
    return this.form.kind === 'STAFF' || this.form.kind === 'IMPREST';
  }

  kindChanged(): void {
    const v = this.vendor();
    if (v && (v.kind === 'EMPLOYEE') !== this.forStaff()) this.vendor.set(null);
  }

  save(): void {
    if (!this.vendor() || !this.form.amount || !this.form.headId || this.form.purpose.trim().length < 5) {
      this.problem.set('Choose who it is for, the amount, the account and say what it is for.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<FinAdvance>('/advances', {
      ...this.form, recoveryPercent: this.form.recoveryPercent || 0, reference: this.form.reference || null, dueDate: this.form.dueDate || null,
      vendorId: this.vendor()!.id,
    }).subscribe({
      next: (a) => {
        this.busy.set(false);
        this.saved.emit(a);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
