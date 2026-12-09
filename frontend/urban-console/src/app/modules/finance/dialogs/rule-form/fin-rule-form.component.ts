import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinHead, FinRule } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';

/** One deduction made from bills: its rate, from what value it applies, and where the money goes. */
@Component({
  selector: 'app-fin-rule-form',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, FinHeadPickerComponent],
  template: `
    <pj-side-panel [open]="open()" [heading]="rule() ? rule()!.code : 'Add a deduction'" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-rule" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <p class="fin-note">Confirm rates and thresholds against current government orders. A change applies to bills entered from now on.</p>
        <pj-field label="Short code"><input class="pj-input pj-mono" name="code" maxlength="20" [(ngModel)]="form.code" /></pj-field>
        <pj-field label="Name"><input class="pj-input" name="name" maxlength="150" [(ngModel)]="form.name" /></pj-field>
        <pj-field label="Kind">
          <select class="pj-input" name="category" [(ngModel)]="form.category" (ngModelChange)="head.set(null)">
            <option value="INCOME_TAX">Income tax at source (chosen on the payee)</option><option value="GST_TDS">GST at source (switched on for the payee)</option>
            <option value="LABOUR_CESS">Labour welfare cess</option><option value="RETENTION">Retention money</option><option value="OTHER">Other recovery, entered by hand</option>
          </select>
        </pj-field>
        <pj-field label="Section or law" [optional]="true"><input class="pj-input" name="section" maxlength="30" [(ngModel)]="form.section" /></pj-field>
        <pj-field label="Rate (%)"><input class="pj-input fin-amount" type="number" min="0" max="100" step="0.001" name="rate" [(ngModel)]="form.rate" /></pj-field>
        <pj-field label="Worked out on">
          <select class="pj-input" name="basis" [(ngModel)]="form.basis"><option value="TAXABLE">The bill without GST</option><option value="GROSS">The whole bill</option></select>
        </pj-field>
        <pj-field label="Applies above (₹)" hint="The order’s value, or the bill’s when there is no order"><input class="pj-input fin-amount" type="number" min="0" step="1" name="threshold" [(ngModel)]="form.threshold" /></pj-field>
        @if (form.category === 'LABOUR_CESS' || form.category === 'RETENTION') {
          <fieldset class="pj-choices">
            <legend>Which bills (none ticked means all)</legend>
            @for (t of billTypes(); track t.id) {
              <label class="pj-choice"><input type="checkbox" [checked]="form.billTypes.includes(t.id)" (change)="toggle(t.id, $any($event.target).checked)" /><span>{{ t.name }}</span></label>
            }
          </fieldset>
        }
        <pj-field label="Money goes to the account" [hint]="form.category === 'RETENTION' ? 'A deposit account kept in Finance' : form.category === 'OTHER' ? 'An income or payable account' : 'A payable account'">
          @for (c of [form.category]; track c) {
            <app-fin-head-picker [head]="head()" (headChange)="head.set($event)"
              [query]="c === 'RETENTION' ? { kind: 'DEPOSIT', notModuleHeld: true } : c === 'OTHER' ? { headType: 'INCOME' } : { kind: 'PAYABLE' }" />
          }
        </pj-field>
        <label class="pj-choice"><input type="checkbox" name="active" [(ngModel)]="form.isActive" /><span>In use</span></label>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-rule" class="pj-btn pj-btn-main" [disabled]="busy()">Save</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinRuleFormComponent {
  readonly open = input(false);
  readonly rule = input<FinRule | null>(null);
  readonly billTypes = input<{ id: string; name: string }[]>([]);
  readonly closed = output<void>();
  readonly saved = output<FinRule>();

  private fin = inject(FinService);
  readonly head = signal<FinHead | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  form = this.blank();

  constructor() {
    effect(() => {
      const open = this.open();
      const r = this.rule();
      untracked(() => {
        if (!open) return;
        this.problem.set('');
        this.form = r
          ? { code: r.code, name: r.name, category: r.category, section: r.section || '', basis: r.basis, rate: r.rate, threshold: r.threshold, billTypes: [...r.billTypes], isActive: r.isActive }
          : this.blank();
        this.head.set(r ? ({ id: r.headId, code: r.accountCode, name: r.accountName } as FinHead) : null);
      });
    });
  }

  private blank() {
    return { code: '', name: '', category: 'INCOME_TAX' as FinRule['category'], section: '', basis: 'TAXABLE' as FinRule['basis'], rate: 0, threshold: 0, billTypes: [] as string[], isActive: true };
  }

  toggle(id: string, on: boolean): void {
    this.form.billTypes = on ? [...this.form.billTypes, id] : this.form.billTypes.filter((t) => t !== id);
  }

  save(): void {
    if (!this.head() || this.form.code.trim().length < 2 || this.form.name.trim().length < 3) {
      this.problem.set('Give the code, name and account.');
      return;
    }
    const body = { ...this.form, section: this.form.section || null, rate: this.form.rate || 0, threshold: this.form.threshold || 0, headId: this.head()!.id };
    const r = this.rule();
    this.busy.set(true);
    this.problem.set('');
    (r ? this.fin.put<FinRule>(`/deduction-rules/${r.id}`, body) : this.fin.post<FinRule>('/deduction-rules', body)).subscribe({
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
