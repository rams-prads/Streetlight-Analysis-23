import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FinHead } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { IconComponent } from '../../../../shared/components/icon/icon.component';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';

interface Row { key: number; code: string; name: string; head: FinHead | null; payee: string; remit: boolean; }

/** Where salaries are owed, and each deduction Payroll may send with the account it goes to and who is paid. */
@Component({
  selector: 'app-fin-payroll-setup',
  standalone: true,
  imports: [IconComponent, SidePanelComponent, FieldComponent, FinHeadPickerComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Payroll accounts" (closed)="closed.emit()">
      <div class="pj-form-stack">
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <pj-field label="Salaries are owed in"><app-fin-head-picker [head]="payable()" (headChange)="payable.set($event)" [query]="{ headType: 'LIABILITY' }" /></pj-field>
        @for (r of rows(); track r.key) {
          <fieldset class="pj-form-stack fin-ask">
            <legend>Deduction {{ r.code || 'new' }}</legend>
            <pj-field label="Code"><input class="pj-input pj-mono" maxlength="30" [value]="r.code" (input)="r.code = $any($event.target).value" /></pj-field>
            <pj-field label="Name"><input class="pj-input" maxlength="120" [value]="r.name" (input)="r.name = $any($event.target).value" /></pj-field>
            <pj-field label="Account"><app-fin-head-picker [head]="r.head" (headChange)="r.head = $event" /></pj-field>
            <label class="fin-check"><input type="checkbox" [checked]="r.remit" (change)="r.remit = $any($event.target).checked" /> Paid over to someone</label>
            <pj-field label="Paid to" [optional]="true"><input class="pj-input" maxlength="150" [value]="r.payee" (input)="r.payee = $any($event.target).value" /></pj-field>
            <button type="button" class="pj-btn pj-btn-tertiary" (click)="remove(r.key)">Remove</button>
          </fieldset>
        }
        <button type="button" class="pj-btn pj-btn-secondary" (click)="add()"><app-icon name="ri-add-line" [size]="18"></app-icon> Add a deduction</button>
      </div>
      <div pjPanelFoot class="fin-foot">
        <button type="button" class="pj-btn pj-btn-main" [disabled]="busy()" (click)="save()">Save</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinPayrollSetupComponent {
  readonly setup = input<any>(null);
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<void>();

  private fin = inject(FinService);
  readonly payable = signal<FinHead | null>(null);
  readonly rows = signal<Row[]>([]);
  readonly busy = signal(false);
  readonly problem = signal('');
  private next = 0;

  constructor() {
    effect(() => {
      const open = this.open();
      untracked(() => {
        const s = this.setup();
        if (!open || !s) return;
        this.payable.set(s.salaryPayableHead);
        this.rows.set(s.deductions.map((d: any) => ({ key: ++this.next, code: d.code, name: d.name, head: d.head, payee: d.payee || '', remit: d.remit })));
        this.problem.set('');
      });
    });
  }

  add(): void {
    this.rows.update((r) => [...r, { key: ++this.next, code: '', name: '', head: null, payee: '', remit: true }]);
  }

  remove(key: number): void {
    this.rows.update((r) => r.filter((x) => x.key !== key));
  }

  save(): void {
    if (!this.payable() || !this.rows().length || this.rows().some((r) => !r.code || !r.name || !r.head)) {
      this.problem.set('Choose the salary account, and give every deduction a code, name and account.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.put('/payroll/setup', {
      salaryPayableHeadId: this.payable()!.id,
      deductions: this.rows().map((r) => ({ code: r.code, name: r.name, headId: r.head!.id, payee: r.payee, remit: r.remit })),
    }).subscribe({
      next: () => { this.busy.set(false); this.closed.emit(); this.saved.emit(); },
      error: (e) => { this.busy.set(false); this.problem.set(errorText(e)); },
    });
  }
}
