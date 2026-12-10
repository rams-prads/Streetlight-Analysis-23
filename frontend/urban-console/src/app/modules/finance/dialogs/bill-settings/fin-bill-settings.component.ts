import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinBillSetup, FinHead } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';

/** What happens beyond the budget, where amounts owed on bills are held, and the pre-audit points for each kind of bill. */
@Component({
  selector: 'app-fin-bill-settings',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, FinHeadPickerComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Bill rules" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-bill-settings" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <pj-field label="When an order or bill needs more than the budget has">
          <select class="pj-input" name="overspend" [(ngModel)]="overspend">
            <option value="BLOCK">Refuse it</option><option value="ESCALATE">Let the commissioner allow it, with a reason</option><option value="OFF">Do not check the budget</option>
          </select>
        </pj-field>
        <pj-field label="Account for amounts owed on passed bills" hint="A payable account"><app-fin-head-picker [head]="creditor()" (headChange)="creditor.set($event)" [query]="{ kind: 'PAYABLE' }" /></pj-field>
        <h3 class="fin-subhead">Pre-audit points, one on each line</h3>
        @for (t of types(); track t.id) {
          <pj-field [label]="t.name" [optional]="true"><textarea class="pj-input" [name]="'c' + t.id" rows="3" [(ngModel)]="points[t.id]"></textarea></pj-field>
        }
        <pj-field label="Why this is changing"><input class="pj-input" name="reason" maxlength="300" [(ngModel)]="reason" /></pj-field>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-bill-settings" class="pj-btn pj-btn-main" [disabled]="busy()">Save</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinBillSettingsComponent {
  readonly open = input(false);
  readonly setup = input<FinBillSetup | null>(null);
  readonly closed = output<void>();
  readonly saved = output<FinBillSetup>();

  private fin = inject(FinService);
  readonly creditor = signal<FinHead | null>(null);
  readonly types = signal<{ id: string; name: string }[]>([]);
  readonly busy = signal(false);
  readonly problem = signal('');
  overspend = 'BLOCK';
  points: Record<string, string> = {};
  reason = '';

  constructor() {
    effect(() => {
      const open = this.open();
      const s = this.setup();
      untracked(() => {
        if (!open || !s) return;
        this.problem.set('');
        this.reason = '';
        this.overspend = s.overspend;
        this.creditor.set(s.creditorHead as FinHead | null);
        this.types.set([{ id: 'ALL', name: 'Every bill' }, ...s.billTypes]);
        this.points = Object.fromEntries(this.types().map((t) => [t.id, (s.checklist[t.id] || []).join('\n')]));
      });
    });
  }

  save(): void {
    if (!this.creditor() || this.reason.trim().length < 5) {
      this.problem.set('Choose the account and say why this is changing.');
      return;
    }
    const checklist = Object.fromEntries(Object.entries(this.points).map(([k, v]) => [k, v.split('\n').map((x) => x.trim()).filter(Boolean)]));
    this.busy.set(true);
    this.problem.set('');
    this.fin.put<FinBillSetup>('/bills/setup', { overspend: this.overspend, creditorHeadId: this.creditor()!.id, checklist, reason: this.reason }).subscribe({
      next: (s) => {
        this.busy.set(false);
        this.saved.emit(s);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
