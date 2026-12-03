import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinRule, FinVendor } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, PjPage, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';

/** Adds a payee, or changes one. Either way someone else verifies the details before the payee is used. */
@Component({
  selector: 'app-fin-vendor-form',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="vendor() ? 'Change ' + vendor()!.name : 'Add a payee'" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-vendor" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        @if (vendor()) { <p class="fin-note">Any change sends the payee back to be verified before the next payment.</p> }
        <pj-field label="Kind">
          <select class="pj-input" name="kind" [(ngModel)]="form.kind">@for (k of kinds; track k.value) { <option [value]="k.value">{{ k.label }}</option> }</select>
        </pj-field>
        <pj-field label="Name" hint="As on the PAN and the bank account"><input class="pj-input" name="name" maxlength="150" [(ngModel)]="form.name" autocomplete="off" /></pj-field>
        <pj-field label="PAN" [optional]="true"><input class="pj-input pj-mono" name="pan" maxlength="10" [(ngModel)]="form.pan" autocomplete="off" /></pj-field>
        <pj-field label="GSTIN" [optional]="true"><input class="pj-input pj-mono" name="gstin" maxlength="15" [(ngModel)]="form.gstin" autocomplete="off" /></pj-field>
        <pj-field label="Income tax deducted from bills" hint="Needs a PAN">
          <select class="pj-input" name="tds" [(ngModel)]="form.tdsRuleId">
            <option value="">None</option>
            @for (r of rules(); track r.id) { <option [value]="r.id">{{ r.section }} · {{ r.name }} ({{ r.rate }}%)</option> }
          </select>
        </pj-field>
        <label class="pj-choice"><input type="checkbox" name="gsttds" [(ngModel)]="form.gstTds" /><span>Deduct GST at source from this supplier (needs a GSTIN)</span></label>
        <pj-field label="Bank name" [optional]="true"><input class="pj-input" name="bank" maxlength="120" [(ngModel)]="form.bankName" /></pj-field>
        <pj-field label="Account number" [optional]="true"><input class="pj-input pj-mono" name="account" maxlength="30" inputmode="numeric" [(ngModel)]="form.accountNumber" autocomplete="off" /></pj-field>
        <pj-field label="IFSC" [optional]="true"><input class="pj-input pj-mono" name="ifsc" maxlength="11" [(ngModel)]="form.ifsc" autocomplete="off" /></pj-field>
        <pj-field label="Mobile" [optional]="true"><input class="pj-input" name="mobile" maxlength="10" inputmode="numeric" [(ngModel)]="form.mobile" /></pj-field>
        <pj-field label="Email" [optional]="true"><input class="pj-input" type="email" name="email" maxlength="150" [(ngModel)]="form.email" /></pj-field>
        <pj-field label="Address" [optional]="true"><input class="pj-input" name="address" maxlength="300" [(ngModel)]="form.address" /></pj-field>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-vendor" class="pj-btn pj-btn-main" [disabled]="busy()">Save for verification</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinVendorFormComponent {
  readonly open = input(false);
  /** The payee being changed, with the full account number; null to add one. */
  readonly vendor = input<FinVendor | null>(null);
  readonly closed = output<void>();
  readonly saved = output<FinVendor>();

  private fin = inject(FinService);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly rules = signal<FinRule[]>([]);
  readonly kinds = [
    { value: 'CONTRACTOR', label: 'Contractor' }, { value: 'SUPPLIER', label: 'Supplier' }, { value: 'ADVOCATE', label: 'Advocate' },
    { value: 'UTILITY', label: 'Utility' }, { value: 'EMPLOYEE', label: 'Employee' }, { value: 'OTHER', label: 'Other payee' },
  ];
  form = this.blank();

  constructor() {
    effect(() => {
      const open = this.open();
      const v = this.vendor();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        this.form = this.blank();
        if (v) {
          for (const key of Object.keys(this.form) as (keyof typeof this.form)[]) (this.form as any)[key] = (v as any)[key] ?? (this.form as any)[key];
          this.form.tdsRuleId = v.tdsRuleId || '';
        }
        this.fin.get<PjPage<FinRule>>('/deduction-rules', { category: 'INCOME_TAX', activeOnly: true, limit: 100 })
          .subscribe({ next: (p) => this.rules.set(p.items), error: (e) => this.problem.set(errorText(e)) });
      });
    });
  }

  private blank() {
    return { kind: 'CONTRACTOR', name: '', pan: '', gstin: '', tdsRuleId: '', gstTds: false, bankName: '', accountNumber: '', ifsc: '', mobile: '', email: '', address: '' };
  }

  save(): void {
    if (this.form.name.trim().length < 3) {
      this.problem.set('Give the payee’s name.');
      return;
    }
    const body = Object.fromEntries(Object.entries(this.form).map(([k, v]) => [k, v === '' ? null : v]));
    const v = this.vendor();
    this.busy.set(true);
    this.problem.set('');
    (v ? this.fin.put<FinVendor>(`/vendors/${v.id}`, body) : this.fin.post<FinVendor>('/vendors', body)).subscribe({
      next: (saved) => {
        this.busy.set(false);
        this.saved.emit(saved);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
