import { Component, OnInit, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FinBankLine, FinCodeName, FinHead } from '../../../../core/models/fin.model';
import { FinService } from '../../../../core/services/fin.service';
import { moneyExact } from '../../../../shared/format/pj-format';
import { FieldComponent, PjSummaryRow, SidePanelComponent, SummaryListComponent } from '../../../../shared/ui';
import { day, errorText } from '../../fin-utils';
import { FinHeadPickerComponent } from '../head-picker/fin-head-picker.component';

/** Something only the bank knew (charges, interest, a direct credit): prepares the voucher for it, with the account suggested
 * from earlier entries like it or from the statement's words, so it usually needs one OK. */
@Component({
  selector: 'app-fin-bank-entry',
  standalone: true,
  imports: [FormsModule, SidePanelComponent, SummaryListComponent, FieldComponent, FinHeadPickerComponent],
  template: `
    <pj-side-panel [open]="open()" heading="Enter in the books" (closed)="closed.emit()">
      <form class="pj-form-stack" id="fin-bank-entry" (submit)="$event.preventDefault(); save()" novalidate>
        @if (problem()) { <p class="fin-problem" role="alert">{{ problem() }}</p> }
        <pj-summary-list [rows]="rows()" />
        @if (because()) { <p class="fin-suggest" role="status"><b>Suggested.</b> {{ because() }} Change it if it is not right.</p> }
        <pj-field [label]="(line()?.amount ?? 0) < 0 ? 'Charge it to' : 'Received on account of'">
          <app-fin-head-picker [head]="head()" (headChange)="head.set($event)" />
        </pj-field>
        <pj-field label="Function">
          <select class="pj-input" name="function" [(ngModel)]="functionId">
            @for (f of functions(); track f.id) { <option [value]="f.id">{{ f.name }}</option> }
          </select>
        </pj-field>
        <pj-field label="What it is for"><input class="pj-input" name="narration" maxlength="500" [(ngModel)]="narration" autocomplete="off" /></pj-field>
        <p class="fin-note">It goes for approval like any voucher, and answers to this statement line once approved.</p>
      </form>
      <div pjPanelFoot class="fin-foot">
        <button type="submit" form="fin-bank-entry" class="pj-btn pj-btn-main" [disabled]="busy()">Send for approval</button>
        <button type="button" class="pj-btn pj-btn-secondary" (click)="closed.emit()">Close</button>
      </div>
    </pj-side-panel>
  `,
})
export class FinBankEntryComponent implements OnInit {
  readonly line = input<FinBankLine | null>(null);
  readonly open = input(false);
  readonly closed = output<void>();
  readonly saved = output<string>();

  private fin = inject(FinService);
  readonly head = signal<FinHead | null>(null);
  readonly functions = signal<FinCodeName[]>([]);
  readonly busy = signal(false);
  readonly problem = signal('');
  readonly rows = signal<PjSummaryRow[]>([]);
  readonly because = signal('');
  functionId = '';
  narration = '';

  constructor() {
    effect(() => {
      const open = this.open();
      const x = this.line();
      untracked(() => {
        if (!open || !x) return;
        this.head.set(null);
        this.because.set('');
        this.problem.set('');
        this.narration = x.description;
        this.fin.get<{ headId: string | null; headCode?: string; headName?: string; headKind?: string; functionId?: string | null; narration?: string | null; because: string | null }>(
          `/recon/lines/${x.id}/suggest`).subscribe({
          next: (s) => {
            if (!s.headId || this.line()?.id !== x.id || this.head()) return;
            this.head.set({ id: s.headId, code: s.headCode, name: s.headName, kind: s.headKind } as FinHead);
            if (s.functionId) this.functionId = s.functionId;
            this.because.set(s.because ?? '');
          },
          error: () => undefined, // no suggestion: the person chooses, as before
        });
        this.rows.set([
          { label: x.amount < 0 ? 'Taken by the bank' : 'Credited by the bank', value: moneyExact(Math.abs(x.amount)) },
          { label: 'On', value: day(x.date) }, { label: 'Statement says', value: x.description },
        ]);
      });
    });
  }

  ngOnInit(): void {
    this.fin.functions().subscribe({ next: (f) => { this.functions.set(f); this.functionId = this.functionId || f[0]?.id || ''; } });
  }

  save(): void {
    if (!this.head() || !this.functionId || this.narration.trim().length < 5) {
      this.problem.set('Choose the account and function, and say what it is for.');
      return;
    }
    this.busy.set(true);
    this.problem.set('');
    this.fin.post<{ number: string }>(`/recon/lines/${this.line()!.id}/voucher`, { headId: this.head()!.id, functionId: this.functionId, narration: this.narration }).subscribe({
      next: (r) => {
        this.busy.set(false);
        this.saved.emit(r.number);
        this.closed.emit();
      },
      error: (e) => {
        this.busy.set(false);
        this.problem.set(errorText(e));
      },
    });
  }
}
