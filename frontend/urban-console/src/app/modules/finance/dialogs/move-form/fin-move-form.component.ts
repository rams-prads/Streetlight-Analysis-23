import { Component, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { forkJoin } from 'rxjs';
import { FinCodeName, FinHead, FinMove } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { FieldComponent, SidePanelComponent } from '../../../../shared/ui';
import { errorText } from '../../fin-utils';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';

/** Asks to move budget from one line to another (re-appropriation); someone else approves. */
@Component({
  selector: 'app-fin-move-form',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, FieldComponent, FinHeadPickerComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Move budget between lines" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-move" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <pj-field label="Fund"><select class="pj-input" name="fund" [(ngModel)]="fundId">@for (f of funds(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select></pj-field>
        <pj-field label="Move from the account"><app-fin-head-picker [head]="from()" (headChange)="from.set($event)" [query]="{ spendable: true }" /></pj-field>
        <pj-field label="From the function"><select class="pj-input" name="ff" [(ngModel)]="fromFunction">@for (f of functions(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select></pj-field>
        <pj-field label="To the account"><app-fin-head-picker [head]="to()" (headChange)="to.set($event)" [query]="{ spendable: true }" /></pj-field>
        <pj-field label="To the function"><select class="pj-input" name="tf" [(ngModel)]="toFunction">@for (f of functions(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }</select></pj-field>
        <pj-field label="Amount (₹)"><input class="pj-input fin-amount" type="number" min="1" step="0.01" name="amount" [(ngModel)]="amount" /></pj-field>
        <pj-field label="Why"><input class="pj-input" name="reason" maxlength="500" [(ngModel)]="reason" /></pj-field>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-move" class="pj-btn pj-btn-main" [disabled]="busy()">Send for approval</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinMoveFormComponent {
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<FinMove>();

  private fin = inject(FinService);
  readonly funds = signal<FinCodeName[]>([]);
  readonly functions = signal<FinCodeName[]>([]);
  readonly from = signal<FinHead | null>(null);
  readonly to = signal<FinHead | null>(null);
  readonly busy = signal(false);
  readonly problem = signal('');
  fundId = '';
  fromFunction = '';
  toFunction = '';
  amount: number | null = null;
  reason = '';

  constructor() {
    effect(() => {
      if (!this.open()) return;
      untracked(() => {
        this.from.set(null);
        this.to.set(null);
        this.amount = null;
        this.reason = '';
        this.problem.set('');
        forkJoin({ funds: this.fin.funds(), functions: this.fin.functions() }).subscribe({
          next: (r) => {
            this.funds.set(r.funds);
            this.functions.set(r.functions);
            this.fundId = r.funds[0]?.id || '';
            this.fromFunction = this.toFunction = r.functions[0]?.id || '';
          },
          error: (e) => this.problem.set(errorText(e)),
        });
      });
    });
  }

  save(): void {
    if (!this.from() || !this.to() || !this.amount || this.reason.trim().length < 5) {
      this.problem.set('Choose both accounts, the amount and why.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<FinMove>('/reappropriations', {
      fundId: this.fundId, fromHeadId: this.from()!.id, fromFunctionId: this.fromFunction, toHeadId: this.to()!.id, toFunctionId: this.toFunction,
      amount: this.amount, reason: this.reason,
    }).subscribe({
      next: (m) => {
        this.busy.set(false);
        this.saved.emit(m);
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
